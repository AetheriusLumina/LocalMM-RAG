import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
// oxlint-disable-next-line no-restricted-imports -- Intercept existing useChat SSE transport while keeping the entire real composer dependency chain.
import { ssePost } from '@/service/base'
import LocalMMChat from '..'

vi.mock('@/service/base', () => ({ sseGet: vi.fn(), ssePost: vi.fn() }))
vi.mock('@/service/debug', () => ({
  stopChatMessageResponding: vi.fn().mockResolvedValue(undefined),
}))
vi.mock('@/next/navigation', () => ({
  useParams: () => ({}),
  usePathname: () => '/localmm/chat',
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}))
vi.mock('@/hooks/use-timestamp', () => ({ default: () => ({ formatTime: () => '10:00 AM' }) }))
vi.mock('@/app/components/base/audio-btn/audio.player.manager', () => ({
  AudioPlayerManager: { getInstance: () => ({ getAudioPlayer: vi.fn(), resetMsgId: vi.fn() }) },
}))

// Keep Chat, ChatInputArea, FileContextProvider, FileListInChatInput and useFile real.
// This catches missing optional-config defaults that a mocked composer cannot expose.
beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe = vi.fn()
      unobserve = vi.fn()
      disconnect = vi.fn()
    },
  )
  vi.mocked(ssePost).mockResolvedValue(undefined)
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      if (url.endsWith('/localmm/api/library'))
        return new Response(
          JSON.stringify({
            books: [],
            tasks: [],
            limits: { max_upload_bytes: 209715200, supported_extensions: ['pdf'] },
          }),
        )
      if (!url.endsWith('/localmm/api/codex/models')) throw new Error(`Unexpected request: ${url}`)
      return new Response(
        JSON.stringify({
          source: 'codex_app_server',
          fetched_at: '2026-10-15T00:00:00Z',
          inference_verified: false,
          defaults: { model: 'sol', reasoning_effort: 'medium' },
          data: [
            {
              id: 'sol',
              model: 'sol',
              displayName: 'Sol',
              isDefault: true,
              inputModalities: ['text', 'image'],
              defaultReasoningEffort: 'medium',
              supportedReasoningEfforts: [{ reasoningEffort: 'medium', description: 'Balanced' }],
            },
          ],
        }),
      )
    }),
  )
})
afterEach(() => {
  vi.unstubAllGlobals()
})

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <LocalMMChat appId="localmm-app" />
    </QueryClientProvider>,
  )
}

it('keeps model controls inside the real composer and lets the user reveal the library', async () => {
  const user = userEvent.setup()
  renderPage()
  const composer = await screen.findByRole('group', { name: 'LocalMM-RAG' })
  expect(
    within(composer).getByPlaceholderText('share.localmm.composerPlaceholder'),
  ).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'share.localmm.answerOptions' }))
  await waitFor(() =>
    expect(screen.getByRole('combobox', { name: 'share.localmm.model' })).toHaveTextContent('Sol'),
  )
  await user.keyboard('{Escape}')
  await user.click(within(composer).getByRole('button', { name: 'share.localmm.addMaterial' }))
  expect(screen.getByRole('button', { name: 'share.localmm.uploadToLibrary' })).toBeInTheDocument()
  await user.keyboard('{Escape}')
  expect(
    screen.queryByRole('complementary', { name: 'share.localmm.libraryTitle' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'share.localmm.libraryTitle' }))
  expect(screen.getByRole('complementary', { name: 'share.localmm.libraryTitle' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'share.localmm.libraryTitle' }))
  expect(
    screen.queryByRole('complementary', { name: 'share.localmm.libraryTitle' }),
  ).not.toBeInTheDocument()
})

it('renders the real independent composer and sends a text question without an upload configuration', async () => {
  const user = userEvent.setup()
  renderPage()
  await user.click(screen.getByRole('button', { name: 'share.localmm.answerOptions' }))
  await waitFor(() =>
    expect(screen.getByRole('combobox', { name: 'share.localmm.model' })).toHaveTextContent('Sol'),
  )
  await user.keyboard('{Escape}')
  const composer = screen.getByRole('textbox')
  await user.type(composer, '什么是冷锋？')
  await user.click(screen.getByRole('button', { name: 'common.operation.send' }))
  expect(ssePost).toHaveBeenCalledWith(
    '/apps/localmm-app/advanced-chat/workflows/draft/run',
    expect.objectContaining({
      body: expect.objectContaining({
        query: '什么是冷锋？',
        files: [],
        inputs: {
          book_selections_json: '[]',
          codex_model: 'sol',
          codex_reasoning_effort: 'medium',
          codex_allow_online: 'true',
          request_control_json: expect.any(String),
        },
      }),
    }),
    expect.objectContaining({ isPublicAPI: false }),
  )
  await waitFor(() => expect(composer).toHaveValue(''))
  // Final Markdown visibility belongs to the deployed-browser acceptance run.
})

it('retains the existing Dify identity on the independent user page', () => {
  renderPage()
  expect(screen.getByRole('img', { name: 'Dify' })).toBeInTheDocument()
})
