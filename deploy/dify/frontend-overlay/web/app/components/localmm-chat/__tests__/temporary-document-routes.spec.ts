import { GET as sourceGET } from '@/app/localmm/api/temporary-contexts/[contextId]/[...source]/route'
import { GET as statusGET } from '@/app/localmm/api/temporary-documents/[documentId]/route'
import { GET as limitsGET } from '@/app/localmm/api/temporary-documents/route'

const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const owner = '11111111-1111-4111-8111-111111111111'
const id = 'a'.repeat(32)
beforeEach(() => {
  profileQuery.mockResolvedValue({ profile: { id: owner } })
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://127.0.0.1:8770')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

it('requires sign-in before requesting document status or source bytes', async () => {
  profileQuery.mockRejectedValue(new Error('signed out'))
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  const result = await limitsGET(new Request('http://localhost/localmm/api/temporary-documents'))
  expect(result.status).toBe(401)
  expect(fetcher).not.toHaveBeenCalled()
})
it('injects the actual account rather than trusting a browser owner header', async () => {
  const fetcher = vi.fn().mockResolvedValue(
    Response.json({
      document: { id, filename: 'lesson.md', stage: 'ready', source_scope: 'temporary_document' },
    }),
  )
  vi.stubGlobal('fetch', fetcher)
  const result = await statusGET(
    new Request(`http://localhost/localmm/api/temporary-documents/${id}`, {
      headers: { 'X-LocalMM-Owner': 'forged-owner' },
    }),
    { params: Promise.resolve({ documentId: id }) },
  )
  expect(result.status).toBe(200)
  expect(fetcher.mock.calls[0]?.[1]?.headers).toEqual({ 'X-LocalMM-Owner': owner })
})
it('rejects arbitrary source targets before contacting the backend', async () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  const result = await sourceGET(
    new Request(`http://localhost/localmm/api/temporary-contexts/${id}/private`),
    { params: Promise.resolve({ contextId: id, source: ['..', 'private'] }) },
  )
  expect(result.status).toBe(400)
  expect(fetcher).not.toHaveBeenCalled()
})
it('streams only a bounded authenticated source type and disables caching', async () => {
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValue(
        new Response('%PDF-owned', { headers: { 'Content-Type': 'application/pdf' } }),
      ),
  )
  const result = await sourceGET(
    new Request(`http://localhost/localmm/api/temporary-contexts/${id}/source`),
    {
      params: Promise.resolve({
        contextId: id,
        source: ['library', 'sources', 'owned', 'v1', 'source.pdf'],
      }),
    },
  )
  expect(result.status).toBe(200)
  expect(result.headers.get('cache-control')).toBe('no-store')
  expect(await result.text()).toBe('%PDF-owned')
})
