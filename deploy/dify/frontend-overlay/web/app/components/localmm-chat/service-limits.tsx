'use client'

import { Button } from '@langgenius/dify-ui/button'
import { queryOptions, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { basePath } from '@/utils/var'
import { formatMiB, serviceLimitsSchema } from './library-contract'

const statusKeys = {
  available: 'localmm.serviceAvailable',
  unavailable: 'localmm.serviceUnavailable',
  stale: 'localmm.serviceStale',
} as const
export function ServiceLimits() {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const query = useQuery(
    queryOptions({
      queryKey: ['localmm', 'service-limits'],
      enabled: open,
      queryFn: async ({ signal }) => {
        const response = await fetch(`${basePath}/localmm/api/service-limits`, {
          signal,
          credentials: 'same-origin',
          cache: 'no-store',
        })
        if (!response.ok) throw new Error('Limits unavailable')
        return serviceLimitsSchema.parse(await response.json())
      },
      retry: false,
      staleTime: 60_000,
      refetchOnWindowFocus: false,
      refetchInterval: open ? 60_000 : false,
    }),
  )
  const unknown = t(($) => $['localmm.notProvided'], { ns: 'share' })
  return (
    <div className="space-y-2">
      <Button
        size="small"
        variant="ghost"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        {t(($) => $['localmm.serviceLimits'], { ns: 'share' })}
      </Button>
      {open && (
        <div className="space-y-2 rounded-lg bg-background-section p-3">
          <Button
            size="small"
            variant="ghost"
            loading={query.isFetching}
            onClick={() => {
              void query.refetch()
            }}
          >
            {t(($) => $['localmm.refreshData'], { ns: 'share' })}
          </Button>
          {query.isError && (
            <p role="alert">{t(($) => $['localmm.limitsUnavailable'], { ns: 'share' })}</p>
          )}
          {query.data?.services.map((service) => (
            <section
              key={service.id}
              aria-label={service.label}
              className="space-y-1 border-t border-divider-subtle pt-2"
            >
              <p className="system-xs-medium">
                {service.label} · {t(($) => $[statusKeys[service.status]], { ns: 'share' })}
              </p>
              {service.id === 'codex' && (
                <p>{t(($) => $['localmm.sharedCodexQuota'], { ns: 'share' })}</p>
              )}
              {service.message && <p>{service.message}</p>}
              {!service.windows?.length && service.id === 'codex' && <p>{unknown}</p>}
              {service.windows?.map((window, index) => (
                // oxlint-disable-next-line react/no-array-index-key -- Provider windows have no stable ID and may repeat labels; these read-only rows contain no interactive state.
                <div key={`${window.label}-${index}`}>
                  <p>
                    {window.label} · {window.window_minutes ?? unknown} min
                  </p>
                  <dl className="grid grid-cols-2 gap-x-2">
                    <dt>{t(($) => $['localmm.quotaUsed'], { ns: 'share' })}</dt>
                    <dd>{window.used_percent == null ? unknown : `${window.used_percent}%`}</dd>
                    <dt>{t(($) => $['localmm.quotaRemaining'], { ns: 'share' })}</dt>
                    <dd>
                      {window.remaining_percent == null ? unknown : `${window.remaining_percent}%`}
                    </dd>
                    <dt>{t(($) => $['localmm.quotaReset'], { ns: 'share' })}</dt>
                    <dd>
                      {window.resets_at == null
                        ? unknown
                        : new Date(window.resets_at * 1000).toLocaleString()}
                    </dd>
                  </dl>
                </div>
              ))}
              <dl className="grid grid-cols-2 gap-x-2">
                <dt>{t(($) => $['localmm.serviceFileLimit'], { ns: 'share' })}</dt>
                <dd>
                  {service.limits.max_file_size_bytes == null
                    ? unknown
                    : formatMiB(service.limits.max_file_size_bytes)}
                </dd>
                <dt>{t(($) => $['localmm.servicePageLimit'], { ns: 'share' })}</dt>
                <dd>{service.limits.max_pages_per_file ?? unknown}</dd>
                <dt>{t(($) => $['localmm.serviceJobFiles'], { ns: 'share' })}</dt>
                <dd>{service.limits.max_files_per_job ?? unknown}</dd>
                <dt>{t(($) => $['localmm.serviceConcurrency'], { ns: 'share' })}</dt>
                <dd>{service.limits.max_concurrent_jobs ?? unknown}</dd>
              </dl>
              <p>
                {t(($) => $['localmm.updatedAt'], { ns: 'share' })}:{' '}
                {new Date(service.updated_at).toLocaleString()}
              </p>
            </section>
          ))}
        </div>
      )}
    </div>
  )
}
