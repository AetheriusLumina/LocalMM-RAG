'use client'

import type { Book, BookSelection, IngestionTask, Library } from './library-contract'
import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { basePath } from '@/utils/var'
import {
  bookKey,
  isActiveTask,
  librarySchema,
  PROJECT_UPLOAD_CAP,
  taskResponseSchema,
  uploadResponseSchema,
} from './library-contract'

const key = ['localmm', 'library']
const url = `${basePath}/localmm/api/library`
async function json(response: Response) {
  if (!response.ok) throw new Error('Library request unavailable')
  return response.json()
}

export function useLibrary() {
  const client = useQueryClient()
  // null means the dynamic enabled library; [] means an explicit empty scope.
  // They must not both silently serialize as "all books" after unchecking.
  const [customSelection, setCustomSelection] = useState<BookSelection[] | null>(null)
  const selection = customSelection ?? []
  const setSelection = (items: BookSelection[]) => setCustomSelection(items.length ? items : null)
  const query = useQuery(
    queryOptions({
      queryKey: key,
      queryFn: async ({ signal }) =>
        librarySchema.parse(
          await json(await fetch(url, { signal, credentials: 'same-origin', cache: 'no-store' })),
        ),
      retry: false,
      staleTime: 0,
      refetchOnWindowFocus: false,
      // Closed controls have not read error/fetch flags yet. Keep their shared query snapshot current when data is unchanged.
      notifyOnChangeProps: 'all',
      // A parser result is not a ready book. Poll the persistent registry until the worker reaches a terminal stage.
      refetchInterval: (query) =>
        query.state.status === 'success' && query.state.data?.tasks.some(isActiveTask)
          ? 2000
          : false,
    }),
  )
  const rememberTask = (task: IngestionTask) => {
    client.setQueryData<Library>(key, (old) =>
      old
        ? { ...old, tasks: [...old.tasks.filter((item) => item.task_id !== task.task_id), task] }
        : old,
    )
    void client.invalidateQueries({ queryKey: key })
  }
  const upload = useMutation({
    mutationFn: async ({ file, title }: { file: File; title: string }) => {
      const policy = query.data?.limits
      if (
        !policy ||
        !title.trim() ||
        title.length > 200 ||
        file.size < 1 ||
        file.size > Math.min(PROJECT_UPLOAD_CAP, policy.max_upload_bytes) ||
        !policy.supported_extensions.includes(file.name.split('.').at(-1)?.toLowerCase() ?? '')
      )
        throw new Error('Unsupported upload')
      // The browser supplies Content-Length for File bodies. Never set that forbidden browser header manually.
      const result = uploadResponseSchema.parse(
        await json(
          await fetch(`${url}/uploads?filename=${encodeURIComponent(file.name)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream' },
            body: file,
            credentials: 'same-origin',
            cache: 'no-store',
          }),
        ),
      )
      if (result.upload.bytes !== file.size || result.upload.filename !== file.name)
        throw new Error('Upload identity mismatch')
      return taskResponseSchema.parse(
        await json(
          await fetch(`${url}/tasks`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              upload_id: result.upload.upload_id,
              title,
              library_id: 'default',
              tier: 'auto',
            }),
            credentials: 'same-origin',
            cache: 'no-store',
          }),
        ),
      ).task
    },
    onSuccess: rememberTask,
    retry: false,
  })
  const retry = useMutation({
    mutationFn: async (taskId: string) => {
      const task = taskResponseSchema.parse(
        await json(
          await fetch(`${url}/tasks/${taskId}/retry`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: '{}',
            credentials: 'same-origin',
            cache: 'no-store',
          }),
        ),
      ).task
      const original = query.data?.tasks.find((item) => item.task_id === taskId)
      // The server may reuse a verified task by source hash across upload IDs.
      // Its authenticated response is authoritative; preserve the library boundary.
      if (task.task_id === taskId || (original && task.library_id !== original.library_id))
        throw new Error('Retry identity mismatch')
      return task
    },
    onSuccess: rememberTask,
    retry: false,
  })
  const remove = useMutation({
    mutationFn: async ({ book_id, version, source_sha256 }: Book) => {
      const result = await json(await fetch(`${url}/remove`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin',
        body: JSON.stringify({ book_id, version, source_sha256 }),
      }))
      if (result?.removed !== true) throw new Error('Removal not confirmed')
      return !!result.cleanup_pending
    },
    onSuccess: async (_, book) => {
      setCustomSelection(old => old?.filter(b => bookKey(b) !== bookKey(book)) ?? null)
      await client.invalidateQueries({ queryKey: key })
    },
    retry: false,
  })
  const books = query.data?.books ?? []
  const selectionValid =
    customSelection === null ||
    (selection.length > 0 &&
      query.isSuccess &&
      selection.every((selected) => books.some((book) => bookKey(book) === bookKey(selected))))
  const toggle = (book: Book, checked: boolean) =>
    setCustomSelection((previous) => {
      const old =
        previous ??
        books
          .filter((item) => item.default_search_enabled)
          .map(({ book_id, version }) => ({ book_id, version }))
      return checked
        ? [
            ...old.filter((item) => bookKey(item) !== bookKey(book)),
            { book_id: book.book_id, version: book.version },
          ]
        : old.filter((item) => bookKey(item) !== bookKey(book))
    })
  const isSelected = (book: Book) =>
    customSelection === null
      ? book.default_search_enabled
      : selection.some((item) => bookKey(item) === bookKey(book))
  return {
    query,
    books,
    selection,
    selectionValid,
    toggle,
    setSelection,
    isSelected,
    defaultScope: customSelection === null,
    upload,
    retry,
    remove,
  }
}
export type LibraryState = ReturnType<typeof useLibrary>
