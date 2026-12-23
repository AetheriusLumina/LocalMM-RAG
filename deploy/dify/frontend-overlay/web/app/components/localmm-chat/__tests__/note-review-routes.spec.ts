import {
  POST as change,
  GET as details,
} from '@/app/localmm/api/learning-notes/[noteId]/details/route'
import { GET as sources } from '@/app/localmm/api/learning-notes/[noteId]/sources/route'
const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const owner = '11111111-1111-4111-8111-111111111111'
const id = 'a'.repeat(32)
const context = { params: Promise.resolve({ noteId: id }) }
const note = {
  owner_id: owner,
  note_id: id,
  question: 'Question',
  markdown: '# Draft',
  state: 'draft',
  review: { revision: 0, status: 'active', events: [] },
}
const body = {
  action: 'flag',
  comment: 'Check the sign.',
  expected_revision: 0,
  request_id: 'e'.repeat(32),
}
function write(value: unknown = body, origin = 'http://localhost') {
  const request = new Request(`http://localhost/localmm/api/learning-notes/${id}/details`, {
    method: 'POST',
    headers: { origin, host: 'localhost', 'Content-Type': 'application/json' },
    body: JSON.stringify(value),
  })
  // The DOM Request fixture filters browser-forbidden headers; emulate the
  // headers that Next actually receives from the ingress, like library tests.
  Object.defineProperty(request, 'headers', {
    value: new Headers({ origin, host: 'localhost', 'content-type': 'application/json' }),
  })
  return request
}
beforeEach(() => {
  vi.clearAllMocks()
  profileQuery.mockResolvedValue({ profile: { id: owner } })
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://host.docker.internal:8770')
  vi.stubEnv('LOCALMM_PUBLIC_ORIGINS', 'http://localhost')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})
it('binds detail reads and writes to the signed-in profile', async () => {
  const fetcher = vi.fn().mockImplementation(async () => Response.json(note))
  vi.stubGlobal('fetch', fetcher)
  expect((await details(new Request('http://localhost'), context)).status).toBe(200)
  expect(fetcher.mock.calls[0]?.[0]).toContain(`?owner=${owner}`)
  expect((await change(write(), context)).status).toBe(200)
  expect(JSON.parse(String(fetcher.mock.calls[1]?.[1]?.body))).toEqual({ ...body, owner_id: owner })
})
it('rejects browser owner overrides and cross-site writes before upstream', async () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  expect((await change(write({ ...body, owner_id: owner }), context)).status).toBe(400)
  expect((await change(write(body, 'https://evil.invalid'), context)).status).toBe(403)
  expect(fetcher).not.toHaveBeenCalled()
})
it('requires login and rejects mismatched upstream ownership', async () => {
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ ...note, owner_id: '22222222-2222-4222-8222-222222222222' }),
      ),
  )
  expect((await details(new Request('http://localhost'), context)).status).toBe(403)
  profileQuery.mockRejectedValue(new Error('signed out'))
  expect((await change(write(), context)).status).toBe(401)
})
it('preserves conflict status and validates identity/body before network work', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({ error: 'changed' }, { status: 409 }))
  vi.stubGlobal('fetch', fetcher)
  expect((await change(write(), context)).status).toBe(409)
  fetcher.mockClear()
  expect((await change(write({ ...body, comment: 'x'.repeat(2001) }), context)).status).toBe(400)
  expect(
    (
      await details(new Request('http://localhost'), {
        params: Promise.resolve({ noteId: '../other' }),
      })
    ).status,
  ).toBe(400)
  expect(fetcher).not.toHaveBeenCalled()
})
it('has an explicit source-reading route with the same owner boundary', async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValue(Response.json({ owner_id: owner, note_id: id, sources: [] }))
  vi.stubGlobal('fetch', fetcher)
  expect((await sources(new Request('http://localhost'), context)).status).toBe(200)
  expect(fetcher.mock.calls[0]?.[0]).toBe(
    `http://host.docker.internal:8770/learning-notes/${id}/sources?owner=${owner}`,
  )
})
