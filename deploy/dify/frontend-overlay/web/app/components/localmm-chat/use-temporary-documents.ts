import type { TemporaryDocument } from './temporary-document-contract'
import { queryOptions, useMutation, useQueries, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { basePath } from '@/utils/var'
import {
  documentActive,
  temporaryDocumentLimits,
  temporaryDocumentResponse,
} from './temporary-document-contract'

const url = `${basePath}/localmm/api/temporary-documents`
class TemporaryStatusUnavailable extends Error {}

// Only retry idempotent status checks. Never resubmit a file or accept a
// missing / mismatched document as ready after a connection problem.
async function readStatus(id: string, signal: AbortSignal) {
  let response: Response
  try {
    response = await fetch(url + '/' + id, { signal, credentials: 'same-origin', cache: 'no-store' })
  } catch (error) {
    if (signal.aborted || !(error instanceof TypeError)) throw error
    throw new TemporaryStatusUnavailable()
  }
  if ([502, 503, 504].includes(response.status)) throw new TemporaryStatusUnavailable()
  const result = temporaryDocumentResponse.parse(await json(response)).document
  if (result.id !== id) throw new Error('临时文档身份已变化。')
  return result
}

async function json(response: Response) {
  if (!response.ok) throw new Error('临时文档服务暂不可用，请重试。')
  return response.json()
}

export function useTemporaryDocuments() {
  const [items, setItems] = useState<TemporaryDocument[]>([])
  const limits = useQuery(
    queryOptions({
      queryKey: ['localmm', 'temporary-documents-limits'],
      queryFn: async ({ signal }) =>
        temporaryDocumentLimits.parse(
          await json(await fetch(url, { signal, credentials: 'same-origin', cache: 'no-store' })),
        ).limits,
      retry: false,
      refetchOnWindowFocus: false,
    }),
  )
  const statuses = useQueries({
    queries: items.map((item) =>
      queryOptions({
        queryKey: ['localmm', 'temporary-document', item.id],
        queryFn: ({ signal }: { signal: AbortSignal }) => readStatus(item.id, signal),
        retry: (failures: number, error: unknown) => error instanceof TemporaryStatusUnavailable && failures < 2,
        retryDelay: (attempt: number) => 450 * (attempt + 1),
        refetchOnWindowFocus: false,
        refetchInterval: (query: { state: { status: string; data?: TemporaryDocument } }) =>
          query.state.status === 'error'
            ? false
            : documentActive(query.state.data ?? item)
              ? 2000
              : false,
      }),
    ),
  })
  const current = items.map((item, index) => statuses[index]?.data ?? item)
  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const policy = limits.data
      if (!policy || items.length + files.length > policy.max_documents)
        throw new Error('本场最多同时选用三份临时文档。')
      // Preflight the entire selection; don't upload a partial unsupported batch.
      for (const file of files) {
        const extension = file.name.split('.').at(-1)?.toLowerCase()
        const cap = extension === 'pdf' ? policy.max_pdf_bytes : policy.max_native_bytes
        if (
          !policy.supported_extensions.some((value) => value === extension) ||
          !file.size ||
          file.size > cap
        )
          throw new Error('本场文档只支持 PDF、DOCX、Markdown；请检查文件大小和格式。')
      }
      for (const file of files) {
        const result = temporaryDocumentResponse.parse(
          await json(
            await fetch(`${url}?filename=${encodeURIComponent(file.name)}`, {
              method: 'POST',
              credentials: 'same-origin',
              headers: { 'Content-Type': 'application/octet-stream' },
              body: file,
            }),
          ),
        ).document
        setItems((previous) => [...previous, result])
      }
    },
    retry: false,
  })
  // A stale pending state must block sending until the user refreshes or removes
  // the attachment, but it must not disable the recovery controls themselves.
  const statusUnavailable = new Set(
    items.filter((_, index) => statuses[index]?.isError).map((item) => item.id),
  )
  const busy =
    upload.isPending ||
    current.some((item) => documentActive(item) && !statusUnavailable.has(item.id))
  const statusError = statusUnavailable.size > 0
  return {
    items: current,
    ids: current.filter((item) => item.stage === 'ready').map((item) => item.id),
    limits,
    busy,
    blocked:
      upload.isPending ||
      upload.isError ||
      current.some((item) => item.stage !== 'ready') ||
      statusError,
    error: upload.error instanceof Error ? upload.error.message : null,
    statusError,
    statusUnavailable,
    add: (files: File[]) => {
      if (files.length) upload.mutate(files)
    },
    acknowledgeUploadError: () => upload.reset(),
    refresh: () => {
      for (const status of statuses) void status.refetch()
    },
    remove: (id: string) => setItems((previous) => previous.filter((item) => item.id !== id)),
    reset: () => {
      setItems([])
      upload.reset()
    },
  }
}
export type TemporaryDocumentsQueue = ReturnType<typeof useTemporaryDocuments>
