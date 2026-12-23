import { describe, expect, it } from 'vitest'
import { buildCodexInputs, selectCodexModel } from '../codex-settings'

const luna = {
  model: 'luna',
  defaultReasoningEffort: 'medium',
  supportedReasoningEfforts: [{ reasoningEffort: 'low' }, { reasoningEffort: 'medium' }],
}

describe('LocalMM Codex request preferences', () => {
  it('replaces the previous message settings and preserves unrelated Start inputs', () => {
    expect(
      buildCodexInputs(
        { topic: 'chapter 3', codex_model: 'old', codex_reasoning_effort: 'ultra' },
        { model: 'luna', reasoning_effort: 'medium' },
        true,
      ),
    ).toEqual({
      topic: 'chapter 3',
      codex_model: 'luna',
      codex_reasoning_effort: 'medium',
      codex_allow_online: 'true',
    })
  })

  it('omits both optional settings when no catalog-backed selection exists', () => {
    expect(
      buildCodexInputs(
        { topic: 'chapter 3', codex_model: 'old', codex_reasoning_effort: 'ultra' },
        undefined,
      ),
    ).toEqual({ topic: 'chapter 3', codex_allow_online: 'false' })
  })

  it('replaces ultra with the selected model default when the new model does not support it', () => {
    expect(selectCodexModel(luna, 'ultra')).toEqual({ model: 'luna', reasoning_effort: 'medium' })
  })

  it('keeps an effort supported by the newly selected model', () => {
    expect(selectCodexModel(luna, 'low')).toEqual({ model: 'luna', reasoning_effort: 'low' })
  })
})
