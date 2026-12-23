'use client'
import type { RequestControl } from './request-control'
import { queryOptions, useQuery } from '@tanstack/react-query'
import { basePath } from '@/utils/var'
import { requestProgressSchema } from './request-progress'

class TemporaryProgressError extends Error {}

export function useRequestProgress(control: RequestControl | null, active: boolean) {
  return useQuery(
    // oxlint-disable-next-line @tanstack/query/exhaustive-deps -- The secret is transport-only; the unique request ID scopes this cache.
    queryOptions({
      queryKey: ['localmm', 'request-progress', control?.request_id],
      enabled: active && control !== null,
      queryFn: async ({ signal }) => {
        if (!control) throw new Error('No active request')
        let response: Response
        try {
          response = await fetch(`${basePath}/localmm/api/chat/progress`, {
            method: 'POST',
            credentials: 'same-origin',
            cache: 'no-store',
            signal,
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(control),
          })
        } catch (error) {
          if (signal.aborted) throw error
          throw new TemporaryProgressError('Progress connection unavailable')
        }
        if ([502, 503, 504].includes(response.status))
          throw new TemporaryProgressError('Progress gateway unavailable')
        if (!response.ok) throw new Error('Progress unavailable')
        return {
          forRequest: control.request_id,
          snapshot: requestProgressSchema.parse(await response.json()),
        }
      },
      // Progress is a read-only poll. Retry briefly without restarting the answer.
      retry: (failures, error) => failures < 2 && error instanceof TemporaryProgressError,
      retryDelay: (attempt) => 750 * 2 ** attempt,
      gcTime: 0,
      staleTime: 0,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
      refetchInterval: (query) =>
        query.state.status === 'error' ||
        ['completed', 'cancelled'].includes(query.state.data?.snapshot.state ?? '')
          ? false
          : 1500,
    }),
  )
}
