import { createRequestControl, requestCancellation } from '../request-control'

afterEach(() => vi.unstubAllGlobals())

it('creates a fresh opaque capability for each turn', () => {
  const first = createRequestControl()
  expect(first.request_id).toMatch(/^[0-9a-f]{32}$/)
  expect(first.cancel_token).toMatch(/^[0-9a-f]{64}$/)
  expect(createRequestControl()).not.toEqual(first)
})

it('sends the same capability to the authenticated same-origin cancel proxy', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ status: 'cancel_requested' }))
  vi.stubGlobal('fetch', fetcher)
  const control = createRequestControl()
  expect(await requestCancellation(control)).toBe('cancel_requested')
  expect(fetcher).toHaveBeenCalledWith(
    expect.stringContaining('/localmm/api/chat/cancel'),
    expect.objectContaining({
      method: 'POST',
      credentials: 'same-origin',
      body: JSON.stringify(control),
      cache: 'no-store',
    }),
  )
})

it('does not turn a failed cancellation request into completion', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({}, { status: 503 })))
  await expect(requestCancellation(createRequestControl())).rejects.toThrow()
})
