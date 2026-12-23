'use client'

import type { LibraryState } from './use-library'
import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'
import { summarizeImportTasks } from './import-history'

const stageKeys = {
  queued: 'localmm.stageQueued',
  parsing: 'localmm.stageParsing',
  normalizing: 'localmm.stageNormalizing',
  indexing: 'localmm.stageIndexing',
  ready: 'localmm.stageReady',
  failed: 'localmm.stageFailed',
  interrupted: 'localmm.stageInterrupted',
} as const
export function IngestionTasks({ library }: { library: LibraryState }) {
  const { t } = useTranslation()
  const tasks = library.query.data?.tasks ?? []
  if (!tasks.length) return null
  const { current, history } = summarizeImportTasks(tasks)
  const row = (task: (typeof tasks)[number], historical = false) => (
    <li
      key={task.task_id}
      className="rounded-lg bg-background-section px-2 py-2 system-xs-regular text-text-secondary"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 wrap-anywhere">{task.title}</span>
        <span className="shrink-0">{t(($) => $[stageKeys[task.stage]], { ns: 'share' })}</span>
      </div>
      {!historical && (task.stage === 'failed' || task.stage === 'interrupted') && (
        <div className="mt-1 space-y-1">
          <p>{task.error_message}</p>
          <Button
            size="small"
            loading={library.retry.isPending}
            onClick={() => library.retry.mutate(task.task_id)}
          >
            {t(($) => $['localmm.retryImport'], { ns: 'share' })}
          </Button>
        </div>
      )}
      {historical && (
        <p className="text-text-quaternary">
          {t(($) => $['localmm.attempt'], { ns: 'share', count: task.attempt })}
        </p>
      )}
    </li>
  )
  return (
    <section
      aria-label={t(($) => $['localmm.importTasks'], { ns: 'share' })}
      className="w-full shrink-0"
    >
      <details className="rounded-xl border border-divider-subtle px-3 py-2">
        <summary className="cursor-pointer system-xs-medium text-text-secondary focus-visible:ring-2 focus-visible:ring-state-accent-solid">
          {t(($) => $['localmm.importTasks'], { ns: 'share' })} ({current.length})
        </summary>
        <ol
          aria-live="polite"
          aria-relevant="additions text"
          className="mt-2 max-h-44 space-y-2 overflow-y-auto"
        >
          {current.map((task) => row(task))}
        </ol>
        {history.length > 0 && (
          <details className="mt-2">
            <summary className="cursor-pointer system-xs-regular text-text-quaternary focus-visible:ring-2 focus-visible:ring-state-accent-solid">
              {t(($) => $['localmm.importHistory'], { ns: 'share' })} ({history.length})
            </summary>
            <ol className="mt-2 max-h-40 space-y-1 overflow-y-auto">
              {history.map((task) => row(task, true))}
            </ol>
          </details>
        )}
        {library.retry.isError && (
          <p role="alert">{t(($) => $['localmm.importFailed'], { ns: 'share' })}</p>
        )}
      </details>
    </section>
  )
}
