import { buildConversationContext, findConversationTurns } from '../conversation-context'

const rows = Array.from({ length: 60 }, (_, index) => [
  {
    id: `q${index}`,
    isAnswer: false,
    content: index === 0 ? '北半球500 hPa不等于地面' : `问题${index}`,
  },
  {
    id: `a${index}`,
    isAnswer: true,
    content: index === 0 ? '原说法需核验[E1]，风向由低到高。' : `回答${index}`,
  },
]).flat()

it('finds literal words across all loaded turns, beyond the recent intent window', () => {
  const turns = findConversationTurns(rows, '北半球 由低到高')
  expect(turns).toHaveLength(1)
  expect(turns[0]).toMatchObject({ answerId: 'a0', ordinal: 1, canReference: true })
  expect(findConversationTurns(rows, '[E1]')[0]?.answerId).toBe('a0')
  expect(findConversationTurns(rows, '[.*]')).toEqual([])
  expect(findConversationTurns(rows, '不存在')).toEqual([])
  expect(findConversationTurns(rows, '  ')).toEqual([])
})

it('does not offer an unanswered question as a quotable assistant response', () => {
  const history = [
    { id: 'q', isAnswer: false, content: '改用两组数据' },
    { id: 'a', isAnswer: true, content: '未核实\n\n<!-- localmm-delivery:v1:insufficient -->' },
  ]
  expect(findConversationTurns(history, '两组')[0]?.canReference).toBe(false)
})

it('normalizes matching only, preserving original question and answer verbatim', () => {
  const input = [
    { id: 'q', isAnswer: false, content: 'Ｓ波段 500 hPa' },
    {
      id: 'a',
      isAnswer: true,
      content: '旧回答**未核验**。\n\n<!-- localmm-delivery:v1:partial -->',
    },
  ]
  expect(findConversationTurns(input, 's波段 HPA')[0]).toMatchObject({
    question: input[0]?.content,
    answer: input[1]?.content,
    canReference: true,
  })
})

it('keeps failed, stopped, missing and oversized answers readable but not selectable', () => {
  const input = [
    { id: 'q1', isAnswer: false, content: '问题失败' },
    { id: 'a1', isAnswer: true, content: '失败', isError: true },
    { id: 'q2', isAnswer: false, content: '问题停止' },
    { id: 'a2', isAnswer: true, content: '停止' },
    { id: 'q3', isAnswer: false, content: '问题过长' },
    { id: 'a3', isAnswer: true, content: '长'.repeat(6000) },
    { id: 'q4', isAnswer: false, content: '问题未完成' },
  ]
  const turns = findConversationTurns(input, '问题', new Set(['a2']))
  expect(turns).toHaveLength(4)
  expect(turns.every((item) => !item.canReference)).toBe(true)
  expect(turns.find((item) => item.answerId === 'a1')?.answer).toBe('失败')
})

it('reserves a user selected old complete pair, then fits the recent pairs chronologically', () => {
  const context = buildConversationContext(rows, new Set(), 'a0')
  expect(context.messages.map((item) => item.content)).toEqual([
    rows[0]?.content,
    rows[1]?.content,
    '问题57',
    '回答57',
    '问题58',
    '回答58',
    '问题59',
    '回答59',
  ])
  expect(context.omitted_messages).toBe(112)
  expect(context.focus_pair).toBe(0)
  expect(buildConversationContext(rows).messages[0]?.content).toBe('问题56')
  expect(buildConversationContext(rows, new Set(), 'a59')).toEqual({
    ...buildConversationContext(rows),
    focus_pair: 3,
  })
})

it('keeps complete numeric/negative original text within the existing total budget', () => {
  const input = [
    { id: 'q0', isAnswer: false, content: '500 hPa不等于地面' },
    { id: 'a0', isAnswer: true, content: '旧'.repeat(5000) },
    { id: 'q1', isAnswer: false, content: '新问题' },
    { id: 'a1', isAnswer: true, content: '新'.repeat(2000) },
  ]
  const result = buildConversationContext(input, new Set(), 'a0')
  expect(result.messages).toHaveLength(2)
  expect(result.messages[0]?.content).toBe('500 hPa不等于地面')
  expect(result.messages[1]?.content).toHaveLength(5000)
  expect(result.messages.reduce((n, item) => n + item.content.length, 0)).toBeLessThanOrEqual(6000)
})

it('does not revive invalid/stopped/oversized selections or inject source footers', () => {
  expect(buildConversationContext(rows, new Set(['a0']), 'a0')).toEqual(
    buildConversationContext(rows, new Set(['a0'])),
  )
  expect(buildConversationContext(rows, new Set(), 'missing')).toEqual(
    buildConversationContext(rows),
  )
  const input = [
    { id: 'q0', isAnswer: false, content: '旧图' },
    {
      id: 'a0',
      isAnswer: true,
      content: '图的说法待核查\n\n来源（教材为PDF页序；上传图片为本次附件）：\n附件链接',
    },
    ...rows,
  ]
  // Use unique ids: only a registered complete pair can be selected.
  input[0]!.id = 'old-q'
  input[1]!.id = 'old-a'
  const result = buildConversationContext(input, new Set(), 'old-a')
  expect(result.messages[1]?.content).toBe('图的说法待核查')
  expect(JSON.stringify(result)).not.toContain('附件链接')
})
