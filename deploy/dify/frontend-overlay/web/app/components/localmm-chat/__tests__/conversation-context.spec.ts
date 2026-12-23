import { buildConversationContext, visibleAnswer } from '../conversation-context'
import deliveryContract from './delivery-contract.json'

describe('conversation intent window', () => {
  it.each(deliveryContract)('consumes the actual DSL decoder contract: $name', (fixture) => {
    // The Python builder tests execute the configured decoder against these same inputs.
    const result = buildConversationContext([
      { id: 'q', isAnswer: false, content: '教材问题' },
      {
        id: 'a',
        isAnswer: true,
        content: fixture.decoded,
        workflowProcess: { status: 'succeeded' },
      },
    ])
    if (fixture.name === 'insufficient navigation' || fixture.name === 'clarification') {
      expect(fixture.context_answer).toBeNull()
      expect(result.messages).toEqual([
        { role: 'user', content: '教材问题' },
        { role: 'assistant', content: '[未得到可用答复，仅保留用户问题。]' },
      ])
      expect(result.omitted_messages).toBe(0)
      return
    }
    expect(result.messages).toEqual(
      fixture.context_answer === null
        ? []
        : [
            { role: 'user', content: '教材问题' },
            { role: 'assistant', content: fixture.context_answer },
          ],
    )
    expect(result.omitted_messages).toBe(fixture.context_answer === null ? 2 : 0)
  })

  it.each(['insufficient', 'clarify'])('keeps changed inputs after %s without carrying the reply', (status) => {
    const result = buildConversationContext(
      [
        { id: 'q1', isAnswer: false, content: '比较 1 和 3' },
        { id: 'a1', isAnswer: true, content: '原说明' },
        { id: 'q2', isAnswer: false, content: '改用 5 和 7' },
        {
          id: 'a2',
          isAnswer: true,
          content: '不可靠 42\n\n<!-- localmm-delivery:v1:' + status + ' -->',
        },
      ],
      new Set(),
      'a2',
    )
    expect(result.messages.map((m) => m.content)).toEqual([
      '比较 1 和 3',
      '原说明',
      '改用 5 和 7',
      '[未得到可用答复，仅保留用户问题。]',
    ])
    expect(result.focus_pair).toBeUndefined()
  })

  it('preserves legacy explanations and incidental status/footer phrases in real content', () => {
    const content =
      '系统的 status:error 不是气象概念。候选原页（仅供继续核查只是一个标签示例。\n\n来源（PDF页序的含义可用于解释定位。'
    const result = buildConversationContext([
      { id: 'q', isAnswer: false, content: '解释这些标签' },
      { id: 'a', isAnswer: true, content },
    ])
    expect(result.messages[1]?.content).toBe(content)
  })

  it('strips a legacy navigation footer without discarding the partial explanation', () => {
    const result = buildConversationContext([
      { id: 'q', isAnswer: false, content: '解释' },
      {
        id: 'a',
        isAnswer: true,
        content: '已核实的部分。\n\n候选原页（仅供继续核查，不代表已经支持问题中的判断）：\n导航',
      },
    ])
    expect(result.messages[1]?.content).toBe('已核实的部分。')
  })

  it('does not treat an embedded marker example as delivery metadata', () => {
    const content = '程序可能使用 <!-- localmm-delivery:v1:error --> 标记。'
    const result = buildConversationContext([
      { id: 'q', isAnswer: false, content: '标记是什么' },
      { id: 'a', isAnswer: true, content },
    ])
    expect(result.messages[1]?.content).toBe(content)
  })

  it('retains completed pairs but strips program source footers from intent', () => {
    const result = buildConversationContext([
      { id: 'q', isAnswer: false, content: '什么是冷锋？' },
      { id: 'a', isAnswer: true, content: '旧答案\n\n来源（PDF页序，非印刷页码）：\n内部元数据' },
    ])
    expect(result).toEqual({
      messages: [
        { role: 'user', content: '什么是冷锋？' },
        { role: 'assistant', content: '旧答案' },
      ],
      omitted_messages: 0,
    })
  })

  it('strips registered image links from historical intent without discarding the explanation', () => {
    const result = buildConversationContext([
      { id: 'q', isAnswer: false, content: '解释这张图' },
      {
        id: 'a',
        isAnswer: true,
        content:
          '只说明可见的风场。\n\n来源（教材为PDF页序；上传图片为本次附件）：\n[E1] 本次上传图片 /localmm/api/chat-attachments/abc',
      },
    ])
    expect(result.messages[1]?.content).toBe('只说明可见的风场。')
  })

  it('excludes stopped, failed, pending and unanswered turns', () => {
    const result = buildConversationContext(
      [
        { id: 'q', isAnswer: false, content: '有效问题' },
        { id: 'a', isAnswer: true, content: '有效回答' },
        { id: 'q2', isAnswer: false, content: '中断问题' },
        { id: 'a2', isAnswer: true, content: '部分流', workflowProcess: { status: 'running' } },
        { id: 'q3', isAnswer: false, content: '失败问题' },
        { id: 'a3', isAnswer: true, content: '失败', isError: true },
        { id: 'q4', isAnswer: false, content: '停止问题' },
        { id: 'a4', isAnswer: true, content: '停止回答' },
      ],
      new Set(['a4']),
    )
    expect(result.messages.map((item) => item.content)).toEqual(['有效问题', '有效回答'])
    expect(result.omitted_messages).toBe(6)
  })

  it('keeps whole recent pairs and records omissions without truncating content', () => {
    const rows = Array.from({ length: 5 }, (_, index) => [
      { id: `q${index}`, isAnswer: false, content: `问题${index}` },
      { id: `a${index}`, isAnswer: true, content: `回答${index}` },
    ]).flat()
    expect(buildConversationContext(rows).messages).toHaveLength(8)
    expect(buildConversationContext(rows).omitted_messages).toBe(2)
    const large = buildConversationContext([
      { id: 'q', isAnswer: false, content: '问题' },
      { id: 'a', isAnswer: true, content: '气'.repeat(6000) },
    ])
    expect(large.messages).toEqual([])
    expect(large.omitted_messages).toBe(2)
  })
})

it('copies just the delivered Markdown and preserves embedded marker examples', () => {
  const text = 'See <!-- localmm-delivery:v1:error --> inside the example.\n\n[original](./source.pdf)'
  expect(visibleAnswer(text + '\r\n\r\n<!-- localmm-delivery:v1:partial -->')).toBe(text)
  expect(visibleAnswer(text)).toBe(text)
})
