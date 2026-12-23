import { GET } from '@/app/localmm/api/codex/models/route'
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

describe('Codex catalog same-origin proxy', () => {
  it('requires the existing Dify session before contacting the local service', async () => {
    profileQuery.mockRejectedValue(new Error('Not signed in'))
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const response = await GET()
    expect(response.status).toBe(401)
    expect(fetchMock).not.toHaveBeenCalled()
  })
  it('rejects a remote configured target and does not expose private upstream errors', async () => {
    profileQuery.mockResolvedValue({})
    vi.stubEnv('LOCALMM_BACKEND_URL', 'https://remote.invalid')
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const response = await GET()
    expect(response.status).toBe(503)
    expect(await response.json()).toEqual({ error: 'Codex catalog unavailable' })
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
