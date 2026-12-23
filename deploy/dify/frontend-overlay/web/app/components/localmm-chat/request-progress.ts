import * as z from 'zod'

export const requestProgressSchema = z
  .object({
    state: z.enum(['waiting', 'running', 'cancel_requested', 'cancelled', 'completed']),
    revision: z.number().int().nonnegative(),
    stage: z.enum([
      'waiting',
      'preparing',
      'context',
      'retrieving',
      'local_answer',
      'preparing_sources',
      'online_review',
      'public_lookup',
      'delivering',
      'stopping',
      'finished',
    ]),
    elapsed_seconds: z.number().int().min(0).max(86400),
    partial_draft: z
      .object({ kind: z.literal('unverified_local_draft'), text: z.string().min(1).max(16000) })
      .strict()
      .nullable(),
  })
  .strict()
export type RequestProgress = z.infer<typeof requestProgressSchema>

// Projection only: the canonical list used for history/context remains intact.
// Once real SSE text arrives it always wins, even if a poll is still in flight.
export function projectProgressDraft<T extends { content: string; isAnswer: boolean }>(
  items: T[],
  progress: RequestProgress | undefined,
  active: boolean,
): T[] {
  if (!active || progress?.state !== 'running' || !progress.partial_draft) return items
  const last = items.at(-1)
  if (!last?.isAnswer || last.content.trim()) return items
  return items.map((item, index) =>
    index === items.length - 1 ? { ...item, content: progress.partial_draft!.text } : item,
  )
}
