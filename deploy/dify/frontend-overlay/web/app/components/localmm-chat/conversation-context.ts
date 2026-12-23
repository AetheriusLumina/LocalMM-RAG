export type ContextItem = {
  id: string
  isAnswer: boolean
  content: string
  isError?: boolean
  workflowProcess?: { status?: string }
}

export type ConversationContext = {
  messages: { role: 'user' | 'assistant'; content: string }[]
  omitted_messages: number
  focus_pair?: number
}

export type ConversationTurn = {
  questionId: string
  answerId?: string
  ordinal: number
  question: string
  answer: string
  canReference: boolean
}

// This exact terminal comment is emitted by the Dify decoder, not inferred
// from incidental status words in an explanation. Old unmarked replies work.
const deliveryMarker =
  /\r?\n\r?\n<!-- localmm-delivery:v1:(answered|partial|insufficient|clarify|error|cancelled) -->$/
// Display and copy the answer, keeping the delivery marker on the raw history
// record for follow-up eligibility and cancellation handling.
export function visibleAnswer(content: string) {
  return content.replace(deliveryMarker, '')
}

const programFooter =
  /\r?\n\r?\n(?:来源（PDF页序，非印刷页码）：|来源（教材为PDF页序；上传图片为本次附件）：|候选原页（仅供继续核查，不代表已经支持问题中的判断）：)(?:\r?\n|$)/

const noReply = '[未得到可用答复，仅保留用户问题。]'

/** Complete recent pairs supply intent only. Never clip a message into a new claim. */
export function buildConversationContext(
  items: ContextItem[],
  stopped = new Set<string>(),
  selectedAnswerId?: string,
): ConversationContext {
  const pairs: ConversationContext['messages'][] = []
  const answerIds: (string | null)[] = []
  for (let index = 0; index < items.length - 1; index++) {
    const question = items[index]!
    const answer = items[index + 1]!
    if (question.isAnswer || !answer.isAnswer || answer.isError || stopped.has(answer.id)) continue
    if (answer.workflowProcess?.status && answer.workflowProcess.status !== 'succeeded') continue
    const questionText = question.content.trim()
    let answerText = answer.content.trim()
    const delivery = answerText.match(deliveryMarker)
    // A correction survives a request for clarification or a lack of sources.
    // A constant marker keeps pair order without importing a failed claim.
    const questionOnly = delivery?.[1] === 'insufficient' || delivery?.[1] === 'clarify'
    if (delivery && !questionOnly && delivery[1] !== 'answered' && delivery[1] !== 'partial') continue
    answerText = questionOnly ? noReply : answerText.replace(deliveryMarker, '')
    // Program-generated links/page footnotes are not conversational assertions.
    answerText = answerText.split(programFooter)[0]!.trim()
    if (!questionText || !answerText) continue
    pairs.push([
      { role: 'user', content: questionText },
      { role: 'assistant', content: answerText },
    ])
    answerIds.push(questionOnly ? null : answer.id)
    index++
  }
  // Explicit selection reserves one WHOLE pair, never a clipped historical claim.
  // The remaining recent pairs share the same existing 8-message/6000-char cap.
  const selectedIndex = answerIds.findIndex((id) => id === selectedAnswerId)
  const selected = pairs[selectedIndex]
  const selectedSize = selected?.reduce((total, item) => total + item.content.length, 0) ?? 0
  const retained: number[] = selected && selectedSize <= 6000 ? [selectedIndex] : []
  let count = retained.length * 2
  let characters = retained.length ? selectedSize : 0
  for (let index = pairs.length - 1; index >= 0; index--) {
    if (retained.includes(index)) continue
    const pair = pairs[index]!
    const size = pair.reduce((total, item) => total + item.content.length, 0)
    if (count + 2 > 8 || characters + size > 6000) break
    retained.push(index)
    count += 2
    characters += size
  }
  retained.sort((a, b) => a - b)
  const messages = retained.flatMap((index) => pairs[index]!)
  const focusPair = retained.indexOf(selectedIndex)
  return {
    messages,
    omitted_messages: items.length - messages.length,
    ...(focusPair >= 0 ? { focus_pair: focusPair } : {}),
  }
}

/** Local literal lookup only. Returned originals remain unverified conversation. */
export function findConversationTurns(
  items: ContextItem[],
  query: string,
  stopped = new Set<string>(),
): ConversationTurn[] {
  const words = query.normalize('NFKC').toLocaleLowerCase().trim().split(/\s+/).filter(Boolean)
  if (!words.length) return []
  const turns: ConversationTurn[] = []
  let ordinal = 0
  for (let index = 0; index < items.length; index++) {
    const question = items[index]!
    if (question.isAnswer) continue
    ordinal++
    const next = items[index + 1]
    const answer = next?.isAnswer ? next : undefined
    const text = `${question.content}\n${answer?.content ?? ''}`
      .normalize('NFKC')
      .toLocaleLowerCase()
    if (!words.every((word) => text.includes(word))) continue
    turns.push({
      questionId: question.id,
      answerId: answer?.id,
      ordinal,
      question: question.content,
      answer: answer?.content ?? '',
      canReference:
        !!answer &&
        buildConversationContext([question, answer], stopped, answer.id).focus_pair === 0,
    })
  }
  return turns.reverse()
}
