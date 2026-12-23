import { GET as libraryGET } from '@/app/localmm/api/library/route'
import { POST as retryPOST } from '@/app/localmm/api/library/tasks/[taskId]/retry/route'
import { GET as taskGET } from '@/app/localmm/api/library/tasks/[taskId]/route'
import { POST as taskPOST } from '@/app/localmm/api/library/tasks/route'
import { POST as uploadPOST } from '@/app/localmm/api/library/uploads/route'
import { GET as limitsGET } from '@/app/localmm/api/service-limits/route'

const profileQuery = vi.hoisted(() => vi.fn())
vi.mock('@/app/get-query-client', () => ({ getQueryClient: () => ({ query: profileQuery }) }))
vi.mock('@/features/account-profile/server', () => ({ serverUserProfileQueryOptions: () => ({}) }))
vi.mock('@/service/console/server', () => ({}))
const id = 'a'.repeat(32)
const task = {
  task_id: id,
  stage: 'queued',
  title: 'Lesson',
  library_id: 'default',
  upload_id: id,
  filename: 'lesson.pdf',
  attempt: 1,
  parent_task_id: null,
  created_at: '2026-10-17T10:00:00Z',
  updated_at: '2026-10-17T10:00:00Z',
  error_code: null,
  error_message: null,
  book_id: null,
  version: null,
}
const library = {
  books: [],
  tasks: [task],
  limits: { max_upload_bytes: 134217728, supported_extensions: ['pdf'] },
}
const request = (path: string, body = '{}', extra: Record<string, string> = {}) => {
  const result = new Request(`http://localhost/localmm/api/${path}`, { method: 'POST', body })
  // happy-dom applies browser forbidden-header rules; Next's server Request receives these real HTTP headers.
  Object.defineProperty(result, 'headers', {
    value: new Headers({
      origin: 'http://localhost',
      'content-type': 'application/json',
      ...extra,
    }),
  })
  return result
}
beforeEach(() => {
  vi.clearAllMocks()
  profileQuery.mockResolvedValue({})
  vi.stubEnv('LOCALMM_BACKEND_URL', 'http://127.0.0.1:8769')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

it('requires the Dify session before every library and limits request', async () => {
  profileQuery.mockRejectedValue(new Error('private session error'))
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  const context = { params: Promise.resolve({ taskId: id }) }
  const responses = await Promise.all([
    libraryGET(),
    limitsGET(),
    taskGET(new Request('http://localhost'), context),
    taskPOST(request('library/tasks')),
    retryPOST(request(`library/tasks/${id}/retry`), context),
    uploadPOST(request('library/uploads?filename=lesson.pdf', 'pdf')),
  ])
  expect(responses.map((response) => response.status)).toEqual([401, 401, 401, 401, 401, 401])
  expect(fetchMock).not.toHaveBeenCalled()
})

it('whitelists records without exposing source paths or unknown operational fields', async () => {
  const fetchMock = vi.fn().mockResolvedValue(
    Response.json({
      ...library,
      tasks: [{ ...task, source_path: 'D:/private', events: ['secret'] }],
      admin_key: 'secret',
    }),
  )
  vi.stubGlobal('fetch', fetchMock)
  const response = await libraryGET()
  expect(await response.json()).toEqual(library)
  expect(response.headers.get('cache-control')).toBe('no-store')
  expect(fetchMock).toHaveBeenCalledWith(
    'http://127.0.0.1:8769/library',
    expect.objectContaining({ redirect: 'error', cache: 'no-store' }),
  )
})

it('rejects cross-origin writes and path-shaped task IDs before upstream access', async () => {
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  expect(
    (await taskPOST(request('library/tasks', '{}', { origin: 'https://external.example' }))).status,
  ).toBe(403)
  expect(
    (
      await taskGET(new Request('http://localhost'), {
        params: Promise.resolve({ taskId: '../private' }),
      })
    ).status,
  ).toBe(400)
  expect(fetchMock).not.toHaveBeenCalled()
})

it('accepts a configured public origin behind a differently named container', async () => {
  vi.stubEnv('LOCALMM_PUBLIC_ORIGINS', 'http://localhost,http://127.0.0.1')
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ task }))
  vi.stubGlobal('fetch', fetchMock)
  const proxied = new Request('http://web-container:3000/localmm/api/library/tasks', {
    method: 'POST',
    body: JSON.stringify({ upload_id: id, title: 'Lesson', library_id: 'default', tier: 'auto' }),
  })
  Object.defineProperty(proxied, 'headers', {
    value: new Headers({
      origin: 'http://127.0.0.1',
      host: '127.0.0.1',
      'content-type': 'application/json',
    }),
  })
  expect((await taskPOST(proxied)).status).toBe(200)
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

it.each([
  ['http://external.example', 'external.example'],
  ['http://127.0.0.1', 'external.example'],
  ['http://127.0.0.1', ''],
  ['', '127.0.0.1'],
])('rejects unconfigured or host-mismatched origins: %s / %s', async (origin, host) => {
  vi.stubEnv('LOCALMM_PUBLIC_ORIGINS', 'http://localhost,http://127.0.0.1')
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  expect((await taskPOST(request('library/tasks', '{}', { origin, host }))).status).toBe(403)
  expect(fetchMock).not.toHaveBeenCalled()
})

it('forwards only upload identity and task parameters, never browser ready assertions or paths', async () => {
  const fetchMock = vi.fn().mockResolvedValue(Response.json({ task }))
  vi.stubGlobal('fetch', fetchMock)
  const response = await taskPOST(
    request(
      'library/tasks',
      JSON.stringify({
        upload_id: id,
        title: 'Lesson',
        library_id: 'default',
        tier: 'auto',
        source_path: 'D:/private',
        stage: 'ready',
      }),
    ),
  )
  expect(response.status).toBe(200)
  expect(JSON.parse(fetchMock.mock.calls[0]![1].body)).toEqual({
    upload_id: id,
    title: 'Lesson',
    library_id: 'default',
    tier: 'auto',
  })
})

it('rejects missing upload length and the project 200MiB ceiling before upstream access', async () => {
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
  expect(
    (
      await uploadPOST(
        request('library/uploads?filename=lesson.pdf', 'pdf', {
          'content-type': 'application/octet-stream',
        }),
      )
    ).status,
  ).toBe(411)
  expect(
    (
      await uploadPOST(
        request('library/uploads?filename=lesson.pdf', 'pdf', {
          'content-type': 'application/octet-stream',
          'content-length': '209715201',
        }),
      )
    ).status,
  ).toBe(413)
  expect(fetchMock).not.toHaveBeenCalled()
})

it('streams a 171.8MiB document when the backend explicitly permits 200MiB', async () => {
  const length = 180162495
  const upload = {
    upload_id: id,
    filename: 'lesson.pdf',
    extension: 'pdf',
    bytes: length,
    sha256: 'b'.repeat(64),
  }
  let received = 0
  const fetchMock = vi.fn().mockImplementation(async (_url, init) => {
    if (!init.method)
      return Response.json({
        ...library,
        limits: { ...library.limits, max_upload_bytes: 209715200 },
      })
    const reader = init.body.getReader()
    while (true) {
      const part = await reader.read()
      if (part.done) break
      received += part.value.byteLength
    }
    return Response.json({ upload })
  })
  vi.stubGlobal('fetch', fetchMock)
  const input = request('library/uploads?filename=lesson.pdf', '', {
    'content-type': 'application/octet-stream',
    'content-length': String(length),
  })
  // Reuse bounded synthetic chunks; no actual textbook or 180MiB allocation.
  let emitted = 0
  const chunk = new Uint8Array(256 * 1024)
  Object.defineProperty(input, 'body', {
    value: new ReadableStream({
      pull(controller) {
        const size = Math.min(chunk.length, length - emitted)
        if (!size) {
          controller.close()
          return
        }
        controller.enqueue(size === chunk.length ? chunk : chunk.subarray(0, size))
        emitted += size
      },
    }),
  })
  const response = await uploadPOST(input)
  expect(response.status).toBe(200)
  expect(received).toBe(length)
  expect(await response.json()).toEqual({ upload })
})

it('honors the smaller configured backend cap even below the frontend ceiling', async () => {
  const fetchMock = vi.fn().mockResolvedValue(Response.json(library))
  vi.stubGlobal('fetch', fetchMock)
  const response = await uploadPOST(
    request('library/uploads?filename=lesson.pdf', 'pdf', {
      'content-type': 'application/octet-stream',
      'content-length': '180162495',
    }),
  )
  expect(response.status).toBe(413)
  expect(fetchMock).toHaveBeenCalledTimes(1)
})

it('streams permitted bytes with their exact length and strips private upload fields', async () => {
  const upload = {
    upload_id: id,
    filename: 'lesson.pdf',
    extension: 'pdf',
    bytes: 3,
    sha256: 'b'.repeat(64),
  }
  let received = ''
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/library')) return Response.json(library)
    received = await new Response(init?.body).text()
    return Response.json({ upload: { ...upload, source_path: 'D:/private' } })
  })
  vi.stubGlobal('fetch', fetchMock)
  const response = await uploadPOST(
    request('library/uploads?filename=lesson.pdf', 'pdf', {
      'content-type': 'application/octet-stream',
      'content-length': '3',
    }),
  )
  expect(response.status).toBe(200)
  expect(received).toBe('pdf')
  expect(await response.json()).toEqual({ upload })
  expect(fetchMock).toHaveBeenLastCalledWith(
    'http://127.0.0.1:8769/library/uploads?filename=lesson.pdf',
    expect.objectContaining({
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream', 'Content-Length': '3' },
    }),
  )
})

it('rejects unsupported formats and misreported byte lengths', async () => {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/library')) return Response.json(library)
    await new Response(init?.body).arrayBuffer()
    return Response.json({})
  })
  vi.stubGlobal('fetch', fetchMock)
  expect(
    (
      await uploadPOST(
        request('library/uploads?filename=lesson.exe', 'pdf', {
          'content-type': 'application/octet-stream',
          'content-length': '3',
        }),
      )
    ).status,
  ).toBe(415)
  expect(
    (
      await uploadPOST(
        request('library/uploads?filename=lesson.pdf', 'pdf', {
          'content-type': 'application/octet-stream',
          'content-length': '2',
        }),
      )
    ).status,
  ).toBe(400)
})

it('preserves safe upstream retry status while removing raw errors', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(Response.json({ traceback: 'D:/private/auth' }, { status: 409 })),
  )
  const response = await retryPOST(request(`library/tasks/${id}/retry`), {
    params: Promise.resolve({ taskId: id }),
  })
  expect(response.status).toBe(409)
  expect(JSON.stringify(await response.json())).not.toContain('private')
})

it('preserves null quota and Unix reset values, excluding account data and unknown limits', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      Response.json({
        updated_at: '2026-10-17T10:00:00Z',
        services: [
          {
            id: 'codex',
            label: 'Codex',
            mode: 'cloud',
            status: 'available',
            windows: [
              {
                label: '5h',
                used_percent: null,
                remaining_percent: null,
                resets_at: 1792238400,
                window_minutes: 300,
                accountId: 'secret',
              },
            ],
            limits: { credits: 55 },
            message: '',
            updated_at: '2026-10-17T10:00:00Z',
            accountId: 'secret',
          },
        ],
      }),
    ),
  )
  const response = await limitsGET()
  const body = await response.json()
  expect(body.services[0].windows[0]).toEqual({
    label: '5h',
    used_percent: null,
    remaining_percent: null,
    resets_at: 1792238400,
    window_minutes: 300,
  })
  expect(body.services[0].limits).toEqual({})
  expect(JSON.stringify(body)).not.toContain('secret')
})

it('rejects configured remote origins and malformed backend stage contracts safely', async () => {
  const fetchMock = vi
    .fn()
    .mockResolvedValue(Response.json({ ...library, tasks: [{ ...task, stage: 'parser_done' }] }))
  vi.stubGlobal('fetch', fetchMock)
  expect((await libraryGET()).status).toBe(503)
  vi.stubEnv('LOCALMM_BACKEND_URL', 'https://external.example')
  fetchMock.mockClear()
  expect((await libraryGET()).status).toBe(503)
  expect(fetchMock).not.toHaveBeenCalled()
})
