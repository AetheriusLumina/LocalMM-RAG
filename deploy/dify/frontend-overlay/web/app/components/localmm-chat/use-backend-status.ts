'use client'

import { queryOptions, useQuery } from '@tanstack/react-query'
import { basePath } from '@/utils/var'
import { backendStatusSchema } from './backend-status'

export function useBackendStatus(enabled: boolean) {
  return useQuery(
    queryOptions({
      queryKey: ['localmm', 'status'],
      enabled,
      queryFn: async ({ signal }) => {
        const response = await fetch(`${basePath}/localmm/api/status`, {
          signal,
          cache: 'no-store',
          credentials: 'same-origin',
        })
        if (!response.ok) throw new Error('Backend status unavailable')
        return backendStatusSchema.parse(await response.json())
      },
      retry: false,
      staleTime: 0,
      refetchOnWindowFocus: false,
      // Stop polling on idle or error; the user can retry a failed status explicitly.
      refetchInterval: (query) =>
        query.state.status === 'success' && query.state.data?.is_busy ? 2_000 : false,
    }),
  )
}
