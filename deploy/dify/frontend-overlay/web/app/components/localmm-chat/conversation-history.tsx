'use client'

import type { ContextItem } from './conversation-context'
import { Button } from '@langgenius/dify-ui/button'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { findConversationTurns } from './conversation-context'

type Props = {
  items: ContextItem[]
  stopped?: Set<string>
  selectedAnswerId?: string
  onSelect: (answerId?: string) => void
  disabled?: boolean
}

/** Read only the currently loaded chat. No persistence, requests or model calls. */
export function ConversationHistory({
  items,
  stopped,
  selectedAnswerId,
  onSelect,
  disabled,
}: Props) {
  const { t } = useTranslation()
  const inputId = useId()
  const [query, setQuery] = useState('')
  const [visible, setVisible] = useState(20)
  const [expanded, setExpanded] = useState<string>()
  const matches = useMemo(
    () => findConversationTurns(items, query, stopped),
    [items, query, stopped],
  )
  return (
    <details className="border-t border-divider-subtle px-4 py-3">
      <summary className="cursor-pointer system-sm-medium text-text-primary focus-visible:ring-2 focus-visible:ring-state-accent-solid">
        {t(($) => $['localmm.historyTitle'], { ns: 'share' })}
      </summary>
      <div className="mt-3 space-y-2">
        <label htmlFor={inputId} className="system-xs-medium text-text-secondary">
          {t(($) => $['localmm.historySearch'], { ns: 'share' })}
        </label>
        <input
          id={inputId}
          type="search"
          value={query}
          maxLength={200}
          className="w-full rounded-lg border border-divider-subtle bg-components-input-bg-normal px-3 py-2 system-sm-regular text-text-primary focus-visible:ring-2 focus-visible:ring-state-accent-solid"
          onChange={(event) => {
            setQuery(event.target.value)
            setVisible(20)
            setExpanded(undefined)
          }}
        />
        <p className="system-xs-regular text-text-tertiary">
          {t(($) => $['localmm.historyScope'], { ns: 'share' })}
        </p>
        {selectedAnswerId && (
          <Button
            size="small"
            variant="ghost"
            onClick={() => onSelect(undefined)}
            disabled={disabled}
          >
            {t(($) => $['localmm.historyClear'], { ns: 'share' })}
          </Button>
        )}
        <p role="status" className="system-xs-regular text-text-tertiary">
          {t(
            ($) =>
              $[
                !query.trim()
                  ? 'localmm.historyHint'
                  : matches.length
                    ? 'localmm.historyCount'
                    : 'localmm.historyNone'
              ],
            { ns: 'share', count: matches.length },
          )}
        </p>
        <ul className="space-y-2">
          {matches.slice(0, visible).map((turn) => (
            <li key={turn.questionId} className="rounded-lg border border-divider-subtle p-2">
              <button
                type="button"
                className="w-full text-left system-xs-medium break-words text-text-primary focus-visible:ring-2 focus-visible:ring-state-accent-solid"
                aria-expanded={expanded === turn.questionId}
                onClick={() =>
                  setExpanded(expanded === turn.questionId ? undefined : turn.questionId)
                }
              >
                {t(($) => $['localmm.historyView'], { ns: 'share', turnNumber: turn.ordinal })}:{' '}
                {turn.question.slice(0, 90)}
              </button>
              {expanded === turn.questionId && (
                <div className="mt-2 space-y-2">
                  {/* Literal originals cannot execute historical markup or pull old attachments. */}
                  {/* oxlint-disable jsx-a11y/no-noninteractive-tabindex -- The named scroll region needs Tab focus for keyboard scrolling. */}
                  <div
                    className="max-h-64 space-y-2 overflow-y-auto system-xs-regular break-words whitespace-pre-wrap text-text-secondary"
                    tabIndex={0}
                    role="region"
                    aria-label={t(($) => $['localmm.historyOriginal'], { ns: 'share' })}
                  >
                    <p>{turn.question}</p>
                    <p>{turn.answer}</p>
                  </div>
                  {/* oxlint-enable jsx-a11y/no-noninteractive-tabindex */}
                  <p className="system-xs-regular text-text-tertiary">
                    {t(($) => $['localmm.historyUnverified'], { ns: 'share' })}
                  </p>
                  <Button
                    size="small"
                    variant="ghost"
                    disabled={disabled || !turn.canReference}
                    onClick={() => onSelect(turn.answerId)}
                  >
                    {t(($) => $['localmm.historyUse'], { ns: 'share' })}
                  </Button>
                  {!turn.canReference && (
                    <p className="system-xs-regular text-text-tertiary">
                      {t(($) => $['localmm.historyUnavailable'], { ns: 'share' })}
                    </p>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
        {visible < matches.length && (
          <Button size="small" variant="ghost" onClick={() => setVisible(visible + 20)}>
            {t(($) => $['localmm.historyMore'], { ns: 'share' })}
          </Button>
        )}
      </div>
    </details>
  )
}
