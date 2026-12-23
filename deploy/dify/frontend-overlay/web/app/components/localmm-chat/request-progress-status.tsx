'use client'
import type { RequestProgress } from './request-progress'
import { useTranslation } from 'react-i18next'

const labels = {
  waiting: 'localmm.progressWaiting',
  preparing: 'localmm.progressPreparing',
  context: 'localmm.progressContext',
  retrieving: 'localmm.progressRetrieving',
  local_answer: 'localmm.progressLocal',
  preparing_sources: 'localmm.progressSources',
  online_review: 'localmm.progressOnline',
  public_lookup: 'localmm.progressPublic',
  delivering: 'localmm.progressDelivering',
  stopping: 'localmm.progressStopping',
  finished: 'localmm.progressFinished',
} as const

export function RequestProgressStatus({
  progress,
  failed,
}: {
  progress?: RequestProgress
  failed: boolean
}) {
  const { t } = useTranslation()
  const key = failed ? 'localmm.progressUnavailable' : labels[progress?.stage ?? 'waiting']
  return (
    <p className="mt-1 px-2 text-center system-xs-regular text-text-accent">
      <span role="status" aria-live="polite">
        {t(($) => $[key], { ns: 'share' })}
      </span>
      {progress && <span aria-hidden="true"> · {progress.elapsed_seconds}s</span>}
    </p>
  )
}
