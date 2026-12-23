import { POST } from '@/app/localmm/api/chat/cancel/route'
const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const control = { request_id: 'a'.repeat(32), cancel_token: 'b'.repeat(64) }
function request(origin = 'http://localhost', body: unknown = control) {
  const result = new Request('http://localhost/localmm/api/chat/cancel', {
    method: 'POST',
    body: JSON.stringify(body),
  })
  // Next receives these headers; happy-dom removes Origin in its browser Request.
  Object.defineProperty(result, 'headers', {
    value: new Headers({ origin, 'Content-Type': 'application/json' }),
  })
  return result
}
beforeEach(() => {
  vi.clearAllMocks()
  profileQuery.mockResolvedValue({})
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})
it('requires Dify sign-in before contacting the backend', async () => {
  profileQuery.mockRejectedValue(new Error('sign in'))
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  expect((await POST(request())).status).toBe(401)
  expect(fetcher).not.toHaveBeenCalled()
})
it.each([
  ['http://foreign.invalid', control],
  ['http://localhost', { ...control, path: 'bad' }],
])('rejects foreign origin or malformed capability', async (origin, body) => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  expect((await POST(request(origin as string, body))).status).toBe(
    origin === 'http://localhost' ? 400 : 403,
  )
  expect(fetcher).not.toHaveBeenCalled()
})
it('forwards only the capability to the trusted local endpoint and strips metadata', async () => {
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://host.docker.internal:8770')
  const fetcher = vi
    .fn()
    .mockResolvedValue(Response.json({ status: 'cancel_requested', private_path: 'hidden' }))
  vi.stubGlobal('fetch', fetcher)
  const response = await POST(request())
  expect(response.status).toBe(200)
  expect(await response.json()).toEqual({ status: 'cancel_requested' })
  expect(fetcher).toHaveBeenCalledWith(
    'http://host.docker.internal:8770/chat/cancel',
    expect.objectContaining({ method: 'POST', body: JSON.stringify(control) }),
  )
})
