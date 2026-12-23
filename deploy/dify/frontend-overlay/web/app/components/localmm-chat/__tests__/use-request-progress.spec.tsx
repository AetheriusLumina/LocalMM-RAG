import type { ReactNode } from 'react'
import type { RequestControl } from '../request-control'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { useRequestProgress } from '../use-request-progress'

const first: RequestControl = { request_id: 'a'.repeat(32), cancel_token: 'b'.repeat(64) }
const second: RequestControl = { request_id: 'c'.repeat(32), cancel_token: 'd'.repeat(64) }
const snapshot = {
  state: 'running',
  revision: 1,
  stage: 'retrieving',
  elapsed_seconds: 1,
  partial_draft: null,
}
function setup(control: RequestControl | null, active: boolean) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const result = renderHook(
    (props: { control: RequestControl | null; active: boolean }) =>
      useRequestProgress(props.control, props.active),
    {
      initialProps: { control, active },
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    },
  )
  return { ...result, client }
}
afterEach(() => vi.unstubAllGlobals())
it('makes no request until accepted and never puts the secret in a query key', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json(snapshot))
  vi.stubGlobal('fetch', fetcher)
  const hook = setup(null, false)
  expect(fetcher).not.toHaveBeenCalled()
  hook.rerender({ control: first, active: true })
  await waitFor(() => expect(hook.result.current.data?.forRequest).toBe(first.request_id))
  expect(
    JSON.stringify(
      hook.client
        .getQueryCache()
        .getAll()
        .map((query) => query.queryKey),
    ),
  ).not.toContain(first.cancel_token)
  expect(fetcher.mock.calls[0]?.[1].body).toBe(JSON.stringify(first))
  hook.rerender({ control: null, active: false })
  expect(hook.result.current.data).toBeUndefined()
})
it('cancels the old poll and ignores a delayed result after changing requests', async () => {
  let release: (value: Response) => void = () => {}
  const slow = new Promise<Response>((resolve) => {
    release = resolve
  })
  const fetcher = vi.fn().mockReturnValueOnce(slow).mockResolvedValue(Response.json(snapshot))
  vi.stubGlobal('fetch', fetcher)
  const hook = setup(first, true)
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1))
  const signal = fetcher.mock.calls[0]?.[1].signal as AbortSignal
  hook.rerender({ control: second, active: true })
  await waitFor(() => expect(hook.result.current.data?.forRequest).toBe(second.request_id))
  expect(signal.aborted).toBe(true)
  await act(async () => {
    release(
      Response.json({
        ...snapshot,
        partial_draft: { kind: 'unverified_local_draft', text: 'OLD PRIVATE DRAFT' },
      }),
    )
  })
  expect(hook.result.current.data?.forRequest).toBe(second.request_id)
  expect(JSON.stringify(hook.result.current.data)).not.toContain('OLD PRIVATE DRAFT')
})

it('recovers progress after a gateway 503 without trusting the previous snapshot', async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json(snapshot))
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ ...snapshot, stage: 'online_review', revision: 2 }))
  vi.stubGlobal('fetch', fetcher)
  const hook = setup(first, true)
  await waitFor(() => expect(hook.result.current.data?.snapshot.revision).toBe(1))
  void hook.client.invalidateQueries({ queryKey: ['localmm', 'request-progress'] })
  await waitFor(() => expect(hook.result.current.failureCount).toBe(1))
  await waitFor(() => expect(hook.result.current.data?.snapshot.revision).toBe(2), {
    timeout: 4000,
  })
  expect(hook.result.current.failureCount).toBe(0)
  expect(fetcher).toHaveBeenCalledTimes(3)
  expect(fetcher.mock.calls.every(([url]) => url.endsWith('/chat/progress'))).toBe(true)
})

it('does not retry an invalid request capability', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 403 }))
  vi.stubGlobal('fetch', fetcher)
  const hook = setup(first, true)
  await waitFor(() => expect(hook.result.current.isError).toBe(true))
  expect(fetcher).toHaveBeenCalledTimes(1)
})

it('stops after two retries if the progress service stays unavailable', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 503 }))
  vi.stubGlobal('fetch', fetcher)
  const hook = setup(first, true)
  await waitFor(() => expect(hook.result.current.isError).toBe(true), { timeout: 4000 })
  expect(fetcher).toHaveBeenCalledTimes(3)
})
