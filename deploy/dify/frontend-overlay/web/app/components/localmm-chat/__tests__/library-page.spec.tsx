import type { ChatProps } from '@/app/components/base/chat/chat'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
// oxlint-disable-next-line no-restricted-imports -- Exercise the existing authenticated useChat owner while intercepting only its network boundary.
import { ssePost } from '@/service/base'
import LocalMMChat from '..'

vi.mock('@/service/base', () => ({ sseGet: vi.fn(), ssePost: vi.fn() }))
vi.mock('@/service/debug', () => ({
  stopChatMessageResponding: vi.fn().mockResolvedValue(undefined),
}))
vi.mock('@/next/navigation', () => ({ useParams: () => ({}), usePathname: () => '/localmm/chat' }))
vi.mock('@/hooks/use-timestamp', () => ({ default: () => ({ formatTime: () => '10:00' }) }))
vi.mock('@/app/components/base/audio-btn/audio.player.manager', () => ({
  AudioPlayerManager: { getInstance: () => ({ getAudioPlayer: vi.fn(), resetMsgId: vi.fn() }) },
}))
vi.mock('../use-codex-settings', () => ({
  useCodexSettings: () => ({
    selection: { model: 'sol', reasoning_effort: 'medium' },
    allowOnline: true,
    catalog: { isFetching: false, refetch: vi.fn() },
  }),
}))
vi.mock('../codex-controls', () => ({ CodexControls: () => null }))
vi.mock('@/app/components/base/chat/chat', () => ({
  default: (props: ChatProps) => (
    <>
      <button onClick={() => props.onSend?.('问题')} disabled={props.inputDisabled}>
        Ask
      </button>
      {props.composerToolbar}
      {props.composerFooter}
    </>
  ),
}))

const taskId = 'a'.repeat(32)
const uploadId = 'b'.repeat(32)
const task = {
  task_id: taskId,
  stage: 'queued',
  title: '小教材',
  library_id: 'default',
  upload_id: uploadId,
  filename: 'lesson.pdf',
  attempt: 1,
  parent_task_id: null as string | null,
  created_at: '2026-10-17T10:00:00Z',
  updated_at: '2026-10-17T10:00:00Z',
  error_code: null as string | null,
  error_message: null as string | null,
  book_id: null as string | null,
  version: null as string | null,
}
const book = {
  book_id: 'lesson',
  version: 'v1',
  title: '小教材',
  library_id: 'default',
  status: 'ready',
  source_sha256: 'c'.repeat(64),
  source_kind: 'pdf',
  locator_kind: 'pdf_page',
}
let data: {
  books: (typeof book)[]
  tasks: (typeof task)[]
  limits: { max_upload_bytes: number; supported_extensions: string[] }
}
let offline = false
let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('matchMedia', () => ({
    matches: true,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  offline = false
  data = {
    books: [],
    tasks: [],
    limits: { max_upload_bytes: 134217728, supported_extensions: ['pdf'] },
  }
  vi.mocked(ssePost).mockResolvedValue(undefined)
  fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/library'))
      return offline ? new Response('{}', { status: 503 }) : Response.json(data)
    if (url.includes('/library/uploads?'))
      return Response.json({
        upload: {
          upload_id: uploadId,
          filename: 'lesson.pdf',
          extension: 'pdf',
          bytes: 3,
          sha256: 'd'.repeat(64),
        },
      })
    if (url.endsWith('/library/tasks') && init?.method === 'POST') {
      data.tasks = [task]
      return Response.json({ task })
    }
    if (url.endsWith('/retry')) {
      const next = { ...task, task_id: 'e'.repeat(32), attempt: 2, parent_task_id: taskId }
      data.tasks.push(next)
      return Response.json({ task: next })
    }
    if (url.endsWith('/service-limits'))
      return Response.json({
        updated_at: '2026-10-17T10:00:00Z',
        services: [
          {
            id: 'codex',
            label: 'Codex',
            status: 'available',
            mode: 'cloud',
            windows: [
              {
                label: '5h',
                used_percent: null,
                remaining_percent: null,
                resets_at: null,
                window_minutes: 300,
              },
            ],
            limits: {},
            message: '',
            updated_at: '2026-10-17T10:00:00Z',
          },
          {
            id: 'mineru',
            label: 'MinerU',
            status: 'available',
            mode: 'local',
            windows: [],
            limits: { max_file_size_bytes: 209715200 },
            message: '',
            updated_at: '2026-10-17T10:00:00Z',
          },
        ],
      })
    throw new Error(`Unexpected fixture URL: ${url}`)
  })
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => vi.unstubAllGlobals())

it('can close the upload form after opening it from the composer plus button', async () => {
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addMaterial' }))
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'share.localmm.uploadToLibrary' })).toBeEnabled(),
  )
  await user.click(screen.getByRole('button', { name: 'share.localmm.uploadToLibrary' }))
  expect(screen.getByLabelText('share.localmm.documentTitle')).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  expect(screen.getByLabelText('share.localmm.documentTitle')).not.toBeVisible()
})

it('bounds the title before uploading a valid long-filename document', async () => {
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  const filename = `${'a'.repeat(210)}.pdf`
  await user.upload(
    screen.getByLabelText('share.localmm.documentFile'),
    new File(['pdf'], filename, { type: 'application/pdf' }),
  )
  expect(screen.getByLabelText('share.localmm.documentTitle')).toHaveValue('a'.repeat(200))
  expect(screen.getByLabelText('share.localmm.documentTitle')).toHaveAttribute('maxlength', '200')
})

it('accepts an active retry reused from another upload of the same source', async () => {
  const original = { ...task, stage: 'failed', error_code: 'parse_failed', error_message: '旧失败' }
  const reused = {
    ...task,
    task_id: 'd'.repeat(32),
    parent_task_id: 'e'.repeat(32),
    upload_id: 'f'.repeat(32),
    attempt: 2,
  }
  data.tasks = [original]
  const user = userEvent.setup()
  showPage()
  await screen.findByText('share.localmm.stageFailed')
  await user.click(screen.getByText(/share.localmm.importTasks/))
  data.tasks = [original, reused]
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ task: reused })))
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryImport' }))
  expect(await screen.findByText('share.localmm.stageQueued')).toBeInTheDocument()
  expect(screen.queryByText('share.localmm.importFailed')).not.toBeInTheDocument()
})

function showPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return {
    ...render(
      <QueryClientProvider client={client}>
        <LocalMMChat appId="localmm-app" />
      </QueryClientProvider>,
    ),
    client,
  }
}

it('sends the preceding completed pair as intent context on the next message', async () => {
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const handlers = vi.mocked(ssePost).mock.calls.at(-1)![2]!
  await act(async () => {
    handlers.onData?.('冷锋的旧回答', true, {
      event: 'message',
      messageId: 'ctx-a',
      conversationId: 'ctx-c',
      taskId: 'ctx-t',
    })
    await handlers.onCompleted?.(false)
  })
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const options = vi.mocked(ssePost).mock.calls.at(-1)![1]
  const body = options.body as { inputs: { conversation_context_json: string } }
  expect(JSON.parse(body.inputs.conversation_context_json)).toEqual({
    messages: [
      { role: 'user', content: '问题' },
      { role: 'assistant', content: '冷锋的旧回答' },
    ],
    omitted_messages: 0,
  })
})

it('uploads a permanent PDF then shows queued, without treating it as a selectable book', async () => {
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  await user.upload(
    screen.getByLabelText('share.localmm.documentFile'),
    new File(['pdf'], 'lesson.pdf', { type: 'application/pdf' }),
  )
  await user.click(screen.getByRole('button', { name: 'share.localmm.importDocument' }))
  expect(await screen.findByText('share.localmm.stageQueued')).toBeInTheDocument()
  expect(screen.queryByRole('checkbox', { name: /小教材/ })).not.toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledWith(
    '/localmm/api/library/tasks',
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({
        upload_id: uploadId,
        title: 'lesson.pdf',
        library_id: 'default',
        tier: 'auto',
      }),
    }),
  )
})

it('sends exact ready book versions and current Codex settings together', async () => {
  data.books = [book, { ...book, book_id: 'second', version: 'v2', title: '第二教材' }]
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  await user.click(await screen.findByRole('checkbox', { name: /小教材/ }))
  await user.click(screen.getByRole('checkbox', { name: /第二教材/ }))
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  // Explicitly reselect after clearing. Empty custom scope must not revert to all.
  await user.click(screen.getByRole('checkbox', { name: /小教材/ }))
  await user.click(screen.getByRole('checkbox', { name: /第二教材/ }))
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({
      body: expect.objectContaining({
        inputs: {
          request_control_json: expect.any(String),
          book_selections_json:
            '[{"book_id":"lesson","version":"v1"},{"book_id":"second","version":"v2"}]',
          codex_model: 'sol',
          codex_reasoning_effort: 'medium',
          codex_allow_online: 'true',
        },
      }),
    }),
    expect.any(Object),
  )
})

it('restores a failed persistent task and creates a new retry attempt', async () => {
  data.tasks = [
    { ...task, stage: 'failed', error_code: 'parse_failed', error_message: '解析未完成' },
  ]
  const user = userEvent.setup()
  showPage()
  expect(await screen.findByText('share.localmm.stageFailed')).toBeInTheDocument()
  await user.click(screen.getByText(/share.localmm.importTasks/))
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryImport' }))
  expect(await screen.findByText('share.localmm.stageQueued')).toBeInTheDocument()
  expect(screen.getByText('share.localmm.stageFailed')).toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledWith(
    `/localmm/api/library/tasks/${taskId}/retry`,
    expect.objectContaining({ method: 'POST', body: '{}' }),
  )
})

it('lets the backend resolve its verified default scope if the list request is unavailable', async () => {
  offline = true
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  expect(await screen.findByText('share.localmm.libraryUnavailable')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({
      body: expect.objectContaining({
        inputs: expect.objectContaining({ book_selections_json: '[]' }),
      }),
    }),
    expect.any(Object),
  )
})

it('blocks an unavailable explicit scope and permits an explicit return to the enabled library', async () => {
  data.books = [book]
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  await user.click(await screen.findByRole('checkbox', { name: /小教材/ }))
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  await user.click(screen.getByRole('checkbox', { name: /小教材/ }))
  offline = true
  await user.click(screen.getByRole('button', { name: 'share.localmm.refreshData' }))
  expect(await screen.findByText('share.localmm.selectionUnavailable')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  await user.click(screen.getByRole('button', { name: 'share.localmm.legacyBook' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({
      body: expect.objectContaining({
        inputs: expect.objectContaining({ book_selections_json: '[]' }),
      }),
    }),
    expect.any(Object),
  )
})

it('shows unknown shared Codex quota without inventing zero and keeps project and MinerU caps separate', async () => {
  const user = userEvent.setup()
  showPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.addDocuments' }))
  await user.click(screen.getByText('share.localmm.modelDetails'))
  await user.click(screen.getByRole('button', { name: 'share.localmm.serviceLimits' }))
  expect(await screen.findByText('share.localmm.sharedCodexQuota')).toBeInTheDocument()
  expect(screen.getAllByText('share.localmm.notProvided').length).toBeGreaterThan(0)
  expect(screen.getByText(/128 MiB/)).toBeInTheDocument()
  expect(screen.getByText(/200 MiB/)).toBeInTheDocument()
  expect(screen.queryByText('0%')).not.toBeInTheDocument()
})
