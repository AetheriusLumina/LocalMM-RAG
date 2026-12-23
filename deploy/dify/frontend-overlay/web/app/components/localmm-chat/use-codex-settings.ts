'use client'

import type { CodexSelection } from './codex-settings'
import { queryOptions, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { basePath } from '@/utils/var'
import { codexCatalogSchema, selectCodexModel } from './codex-settings'

export function useCodexSettings() {
  const [localOnly, selectLocalOnly] = useState(() => {
    try {
      return window.localStorage.getItem('localmm.localOnly') === 'true'
    }
    catch {
      return false
    }
  })
  function setLocalOnly(next: boolean) {
    selectLocalOnly(next)
    try {
      window.localStorage.setItem('localmm.localOnly', String(next))
    }
    catch {
      // Private browsing may allow only this tab's in-memory preference.
    }
  }
  const [requestedSelection, setRequestedSelection] = useState<CodexSelection>()
  // This project-specific service is outside Dify's generated console contract.
  // The same-origin route checks the Dify session and never exposes app-server credentials.
  const catalog = useQuery(
    queryOptions({
      queryKey: ['localmm', 'codex-models'],
      queryFn: async ({ signal }) => {
        const response = await fetch(`${basePath}/localmm/api/codex/models`, {
          signal,
          cache: 'no-store',
          credentials: 'same-origin',
        })
        if (!response.ok) throw new Error('Codex catalog unavailable')
        return codexCatalogSchema.parse(await response.json())
      },
      staleTime: 300_000,
      refetchInterval: 300_000,
      retry: false,
    }),
  )
  const models = catalog.data?.data ?? []
  // Establish the selection session once, when its first authoritative defaults arrive.
  // Later catalog changes validate that choice; they never replace it automatically.
  if (!requestedSelection && catalog.data) {
    const initialModel =
      models.find((item) => item.model === catalog.data.defaults.model) ??
      models.find((item) => item.isDefault) ??
      models[0]
    if (initialModel)
      setRequestedSelection(selectCodexModel(initialModel, catalog.data.defaults.reasoning_effort))
  }
  const selectedModel = models.find((item) => item.model === requestedSelection?.model)
  const selectionValid = !!selectedModel?.supportedReasoningEfforts.some(
    (effort) => effort.reasoningEffort === requestedSelection?.reasoning_effort,
  )
  const allowOnline = !localOnly && catalog.isSuccess && !catalog.isFetching && selectionValid

  return {
    catalog,
    models,
    selectedModel,
    selection: requestedSelection,
    selectionValid,
    localOnly,
    setLocalOnly,
    allowOnline,
    setSelection: setRequestedSelection,
  }
}

export type CodexSettings = ReturnType<typeof useCodexSettings>
