'use client'

import type { CodexSettings } from './use-codex-settings'
import { Button } from '@langgenius/dify-ui/button'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { selectCodexModel } from './codex-settings'

export function CodexControls({
  settings,
  compact = false,
}: {
  settings: CodexSettings
  compact?: boolean
}) {
  const { t } = useTranslation()
  const { catalog, models, selectedModel, selection, selectionValid, setSelection } = settings
  const modelLabelId = useId()
  const effortLabelId = useId()
  const disabled = catalog.isFetching || catalog.isError || !models.length
  const modelItems = models.map((model) => ({ value: model.model, label: model.displayName }))
  const effortItems =
    selectedModel?.supportedReasoningEfforts.map((effort) => ({
      value: effort.reasoningEffort,
      label: effort.reasoningEffort,
    })) ?? []

  return (
    <div
      className={
        compact ? 'pointer-events-auto min-w-0' : 'pointer-events-auto mt-2 space-y-1 px-1'
      }
    >
      <label className="flex items-center gap-2 system-xs-medium text-text-secondary">
        <input
          type="checkbox"
          checked={settings.localOnly}
          onChange={event => settings.setLocalOnly(event.target.checked)}
        />
        仅本地回答（不调用 Codex）
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <span
          id={modelLabelId}
          className={compact ? 'sr-only' : 'system-xs-medium text-text-tertiary'}
        >
          {t(($) => $['localmm.model'], { ns: 'share' })}
        </span>
        <Select<string>
          items={modelItems}
          value={selectedModel?.model ?? null}
          disabled={disabled}
          onValueChange={(value) => {
            const model = models.find((item) => item.model === value)
            if (model) setSelection(selectCodexModel(model, selection?.reasoning_effort))
          }}
        >
          <SelectTrigger
            size="small"
            aria-labelledby={modelLabelId}
            className={
              compact
                ? 'w-auto max-w-52 min-w-0 border-0 bg-transparent shadow-none'
                : 'w-auto max-w-full min-w-36'
            }
          >
            <SelectValue placeholder="Codex" />
          </SelectTrigger>
          <SelectContent>
            {modelItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                <SelectItemText>{item.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span
          id={effortLabelId}
          className={compact ? 'sr-only' : 'system-xs-medium text-text-tertiary'}
        >
          {t(($) => $['localmm.effort'], { ns: 'share' })}
        </span>
        <Select<string>
          items={effortItems}
          value={selectionValid ? (selection?.reasoning_effort ?? null) : null}
          disabled={disabled || !selectedModel}
          onValueChange={(value) => {
            if (selectedModel && value)
              setSelection({ model: selectedModel.model, reasoning_effort: value })
          }}
        >
          <SelectTrigger
            size="small"
            aria-labelledby={effortLabelId}
            className={
              compact ? 'w-auto min-w-16 border-0 bg-transparent shadow-none' : 'w-auto min-w-20'
            }
          >
            <SelectValue placeholder="—" />
          </SelectTrigger>
          <SelectContent>
            {effortItems.map((item) => (
              <SelectItem key={item.value} value={item.value}>
                <SelectItemText>{item.label}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {!compact && (
          <Button
            size="small"
            variant="ghost"
            disabled={catalog.isFetching}
            onClick={() => {
              void catalog.refetch()
            }}
          >
            {t(($) => $['localmm.refresh'], { ns: 'share' })}
          </Button>
        )}
      </div>
      {catalog.isError ? (
        <p role="alert" className="system-xs-regular text-text-warning">
          {t(($) => $['localmm.catalogError'], { ns: 'share' })}
        </p>
      ) : selection && !selectionValid && !catalog.isFetching ? (
        <p role="alert" className="system-xs-regular text-text-warning">
          {t(($) => $['localmm.selectionInvalid'], {
            ns: 'share',
            model: selection.model,
            effort: selection.reasoning_effort,
          })}
        </p>
      ) : !compact ? (
        <p role="status" className="system-xs-regular text-text-quaternary">
          {catalog.isFetching
            ? t(($) => $['localmm.catalogLoading'], { ns: 'share' })
            : t(($) => $['localmm.catalogReady'], {
                ns: 'share',
                count: models.length,
                time: catalog.data ? new Date(catalog.data.fetched_at).toLocaleTimeString() : '',
              })}
        </p>
      ) : null}
    </div>
  )
}
