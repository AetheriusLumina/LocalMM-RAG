import { GET } from '@/app/localmm/api/chat-attachments/[attachmentId]/route'
import { POST } from '@/app/localmm/api/chat-attachments/route'

const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const id = 'a'.repeat(32)
const item = {
  id,
  filename: 'weather.png',
  sha256: 'b'.repeat(64),
  bytes: 3,
  width: 12,
  height: 9,
  media_type: 'image/png',
}
function request(extra: Record<string, string> = {}) {
  const req = new Request('http://localhost/localmm/api/chat-attachments?filename=weather.png', {
    method: 'POST',
    body: 'png',
  })
  Object.defineProperty(req, 'headers', {
    value: new Headers({
      origin: 'http://localhost',
      'content-length': '3',
      'content-type': 'image/png',
      ...extra,
    }),
  })
  return req
}
beforeEach(() => {
  profileQuery.mockResolvedValue({})
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://127.0.0.1:8770')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  vi.clearAllMocks()
})

it('requires sign-in and same origin before forwarding image bytes', async () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  profileQuery.mockRejectedValue(new Error('private'))
  expect((await POST(request())).status).toBe(401)
  expect(
    (await GET(new Request('http://localhost'), { params: Promise.resolve({ attachmentId: id }) }))
      .status,
  ).toBe(401)
  profileQuery.mockResolvedValue({})
  expect((await POST(request({ origin: 'http://foreign' }))).status).toBe(403)
  expect(fetcher).not.toHaveBeenCalled()
})

it('forwards bounded originals and whitelists the public metadata', async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValue(Response.json({ attachment: { ...item, path: 'PRIVATE' } }, { status: 201 }))
  vi.stubGlobal('fetch', fetcher)
  const response = await POST(request())
  expect(response.status).toBe(201)
  expect(await response.json()).toEqual({ attachment: item })
  expect(fetcher.mock.calls[0]?.[0]).toBe(
    'http://127.0.0.1:8770/chat-attachments?filename=weather.png',
  )
  expect(fetcher.mock.calls[0]?.[1]?.headers['Content-Length']).toBe('3')
})

it('rejects traversal IDs and oversized uploads before fetch', async () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  expect(
    (
      await GET(new Request('http://localhost'), {
        params: Promise.resolve({ attachmentId: '../a' }),
      })
    ).status,
  ).toBe(400)
  expect((await POST(request({ 'content-length': String(12 * 1024 * 1024 + 1) }))).status).toBe(413)
  expect(fetcher).not.toHaveBeenCalled()
})

it('returns verified image bytes without caching or content sniffing', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(new Response('image', { headers: { 'content-type': 'image/png' } })),
  )
  const response = await GET(new Request('http://localhost'), {
    params: Promise.resolve({ attachmentId: id }),
  })
  expect(response.status).toBe(200)
  expect(await response.text()).toBe('image')
  expect(response.headers.get('cache-control')).toBe('no-store')
  expect(response.headers.get('x-content-type-options')).toBe('nosniff')
})
