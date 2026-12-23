import { POST } from '@/app/localmm/api/chat/progress/route'
const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const control = { request_id: 'a'.repeat(32), cancel_token: 'b'.repeat(64) }
function request(origin = 'http://localhost', body: unknown = control) {
  const req = new Request('http://localhost/localmm/api/chat/progress', {
    method: 'POST',
    body: JSON.stringify(body),
  })
  Object.defineProperty(req, 'headers', {
    value: new Headers({ origin, 'Content-Type': 'application/json' }),
  })
  return req
}
beforeEach(() => {
  vi.clearAllMocks()
  profileQuery.mockResolvedValue({})
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})
it('requires sign-in and same-origin before forwarding the capability', async () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  profileQuery.mockRejectedValueOnce(new Error('sign-in'))
  expect((await POST(request())).status).toBe(401)
  expect((await POST(request('http://foreign.invalid'))).status).toBe(403)
  expect(
    (await POST(request('http://localhost', { ...control, question: 'private' }))).status,
  ).toBe(400)
  expect(fetcher).not.toHaveBeenCalled()
})
it('forwards a POST body only to the fixed local endpoint', async () => {
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://host.docker.internal:8770')
  const result = {
    state: 'running',
    stage: 'retrieving',
    revision: 1,
    elapsed_seconds: 3,
    partial_draft: null,
  }
  const fetcher = vi.fn().mockResolvedValue(Response.json(result))
  vi.stubGlobal('fetch', fetcher)
  const response = await POST(request())
  expect(await response.json()).toEqual(result)
  expect(fetcher).toHaveBeenCalledWith(
    'http://host.docker.internal:8770/chat/progress',
    expect.objectContaining({ method: 'POST', body: JSON.stringify(control), cache: 'no-store' }),
  )
})
