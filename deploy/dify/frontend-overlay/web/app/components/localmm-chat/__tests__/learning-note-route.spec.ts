import { GET } from '@/app/localmm/api/learning-notes/[noteId]/route'
const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const owner = '11111111-1111-4111-8111-111111111111'
const other = '22222222-2222-4222-8222-222222222222'
const noteId = 'a'.repeat(32)
const context = { params: Promise.resolve({ noteId }) }
beforeEach(() => {
  vi.clearAllMocks()
  profileQuery.mockResolvedValue({ profile: { id: owner } })
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://host.docker.internal:8770')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})
it('requires a signed-in profile and never accepts a browser owner override', async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValue(
      Response.json({ owner_id: owner, note_id: noteId, markdown: '# 草稿 $x^2$', state: 'draft' }),
    )
  vi.stubGlobal('fetch', fetcher)
  const response = await GET(
    new Request(`http://localhost/localmm/api/learning-notes/${noteId}?owner=${other}`),
    context,
  )
  expect(response.status).toBe(200)
  expect(fetcher.mock.calls[0]?.[0]).toBe(
    `http://host.docker.internal:8770/learning-notes/${noteId}?owner=${owner}`,
  )
  expect(await response.text()).toContain('$x^2$')
  expect(response.headers.get('content-disposition')).toContain('attachment;')
  profileQuery.mockRejectedValue(new Error('signed out'))
  fetcher.mockClear()
  expect((await GET(new Request('http://localhost'), context)).status).toBe(401)
  expect(fetcher).not.toHaveBeenCalled()
})
it('rejects a different returned owner rather than exposing its Markdown', async () => {
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ owner_id: other, note_id: noteId, markdown: 'secret', state: 'draft' }),
      ),
  )
  const response = await GET(new Request('http://localhost'), context)
  expect(response.status).toBe(403)
  expect(await response.text()).not.toContain('secret')
})
it('rejects malformed identities before contacting the backend', async () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  expect(
    (
      await GET(new Request('http://localhost'), {
        params: Promise.resolve({ noteId: '../other' }),
      })
    ).status,
  ).toBe(400)
  expect(fetcher).not.toHaveBeenCalled()
})
