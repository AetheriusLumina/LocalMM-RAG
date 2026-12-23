import { projectProgressDraft, requestProgressSchema } from '../request-progress'
const progress = {
  state: 'running',
  revision: 2,
  stage: 'online_review',
  elapsed_seconds: 5,
  partial_draft: { kind: 'unverified_local_draft', text: '待核验 [E1]' },
}
it('accepts only bounded progress and strips no private response fields silently', () => {
  expect(requestProgressSchema.parse(progress)).toEqual(progress)
  expect(requestProgressSchema.safeParse({ ...progress, private_path: '/secret' }).success).toBe(
    false,
  )
  expect(requestProgressSchema.safeParse({ ...progress, stage: 'raw-model-thought' }).success).toBe(
    false,
  )
  expect(
    requestProgressSchema.safeParse({
      ...progress,
      partial_draft: { ...progress.partial_draft, text: 'x'.repeat(16001) },
    }).success,
  ).toBe(false)
})
it('projects only an empty current assistant without mutating canonical history', () => {
  const items = [
    { id: 'u', isAnswer: false, content: 'question' },
    { id: 'a', isAnswer: true, content: '' },
  ]
  const preview = projectProgressDraft(items, requestProgressSchema.parse(progress), true)
  expect(preview[1]?.content).toBe('待核验 [E1]')
  expect(items[1]?.content).toBe('')
  expect(projectProgressDraft(items, requestProgressSchema.parse(progress), false)).toBe(items)
})
it('never overrides delivered text, stopped/completed requests or user messages', () => {
  const answer = [{ id: 'a', isAnswer: true, content: 'canonical final' }]
  expect(projectProgressDraft(answer, requestProgressSchema.parse(progress), true)).toBe(answer)
  const empty = [{ id: 'a', isAnswer: true, content: '' }]
  for (const state of ['completed', 'cancelled', 'cancel_requested'] as const)
    expect(
      projectProgressDraft(empty, requestProgressSchema.parse({ ...progress, state }), true),
    ).toBe(empty)
  const user = [{ id: 'u', isAnswer: false, content: '' }]
  expect(projectProgressDraft(user, requestProgressSchema.parse(progress), true)).toBe(user)
})
