import * as z from 'zod'

// The external project service owns this schema; no Dify-generated DTO is replaced.
export const codexCatalogSchema = z.object({
  source: z.literal('codex_app_server'),
  fetched_at: z.iso.datetime({ offset: true }),
  inference_verified: z.literal(false),
  defaults: z.object({ model: z.string(), reasoning_effort: z.string() }),
  data: z
    .array(
      z.object({
        id: z.string(),
        model: z.string(),
        displayName: z.string(),
        isDefault: z.boolean(),
        inputModalities: z.array(z.string()),
        defaultReasoningEffort: z.string(),
        supportedReasoningEfforts: z
          .array(z.object({ reasoningEffort: z.string(), description: z.string() }))
          .min(1),
      }),
    )
    .min(1),
})
export type CodexCatalog = z.infer<typeof codexCatalogSchema>
export type CodexSelection = { model: string; reasoning_effort: string }
type SelectableModel = {
  model: string
  defaultReasoningEffort: string
  supportedReasoningEfforts: { reasoningEffort: string }[]
}

export function selectCodexModel(model: SelectableModel, preferredEffort?: string): CodexSelection {
  const supported = model.supportedReasoningEfforts
  const effort =
    supported.find((item) => item.reasoningEffort === preferredEffort) ??
    supported.find((item) => item.reasoningEffort === model.defaultReasoningEffort) ??
    supported[0]
  if (!effort) throw new Error('Model has no supported reasoning effort')
  return { model: model.model, reasoning_effort: effort.reasoningEffort }
}

export function buildCodexInputs(
  inputs: Record<string, unknown>,
  selection?: CodexSelection,
  allowOnline = false,
) {
  // Preferences are per-message: never inherit an earlier message's Codex fields.
  const {
    codex_model: _oldModel,
    codex_reasoning_effort: _oldEffort,
    codex_allow_online: _oldPermission,
    ...rest
  } = inputs
  return selection
    ? {
        ...rest,
        codex_model: selection.model,
        codex_reasoning_effort: selection.reasoning_effort,
        codex_allow_online: allowOnline ? 'true' : 'false',
      }
    : { ...rest, codex_allow_online: 'false' }
}
