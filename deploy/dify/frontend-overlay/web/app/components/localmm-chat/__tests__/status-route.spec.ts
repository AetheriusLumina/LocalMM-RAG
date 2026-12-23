import { GET } from '@/app/localmm/api/status/route'

const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))

beforeEach(() => {
  vi.clearAllMocks()
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

it('requires the Dify session before requesting backend status', async () => {
  profileQuery.mockRejectedValue(new Error('Not signed in'))
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  expect((await GET()).status).toBe(401)
  expect(fetchMock).not.toHaveBeenCalled()
})

it('returns only readiness and busy state from the fixed local backend', async () => {
  profileQuery.mockResolvedValue({})
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://127.0.0.1:8769')
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(
      JSON.stringify({
        status: 'ready',
        is_busy: true,
        model: 'private-model',
        corpus_sha256: 'private-corpus',
      }),
    ),
  )
  vi.stubGlobal('fetch', fetchMock)
  const response = await GET()
  expect(response.status).toBe(200)
  expect(await response.json()).toEqual({ status: 'ready', is_busy: true })
  expect(fetchMock).toHaveBeenCalledWith(
    'http://127.0.0.1:8769/health',
    expect.objectContaining({ cache: 'no-store', redirect: 'error' }),
  )
})

it('does not infer idle when the backend omits busy state', async () => {
  profileQuery.mockResolvedValue({})
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(new Response(JSON.stringify({ status: 'ready' }))),
  )
  expect((await GET()).status).toBe(503)
})
