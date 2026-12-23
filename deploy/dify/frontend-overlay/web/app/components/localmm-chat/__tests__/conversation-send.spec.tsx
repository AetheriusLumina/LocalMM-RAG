import type { ChatProps } from '@/app/components/base/chat/chat'
import { fireEvent, render, screen } from '@testing-library/react'
import LocalMMChat from '..'

const state = vi.hoisted(() => ({
  accepted: false,
  restart: vi.fn(),
  send: vi.fn(),
  documentIds: [] as string[],
  documentBlocked: false,
}))
vi.mock('@/app/components/base/chat/chat/hooks', () => ({
  useChat: () => ({
    chatList: [
      { id: 'q0', isAnswer: false, content: '500 hPa' },
      { id: 'a0', isAnswer: true, content: '旧回答未核验' },
    ],
    isResponding: false,
    handleSend: async (_path: string, _data: unknown, options: { onSendAccepted: () => void }) => {
      state.send(_data)
      if (!state.accepted) return false
      options.onSendAccepted()
      return true
    },
    handleStop: vi.fn(),
    handleRestart: state.restart,
  }),
}))
vi.mock('@/app/components/base/chat/chat', () => ({
  default: (props: ChatProps) => (
    <>
      {props.composerToolbar}
      <button onClick={() => props.onSend?.('为什么')}>Ask</button>
    </>
  ),
}))
vi.mock('../use-codex-settings', () => ({
  useCodexSettings: () => ({ allowOnline: false, selection: undefined, catalog: {} }),
}))
vi.mock('../use-attachments', () => ({
  useAttachments: () => ({ items: [], ids: [], busy: false, reset: vi.fn() }),
}))
vi.mock('../use-temporary-documents', () => ({
  useTemporaryDocuments: () => ({
    items: [],
    ids: state.documentIds,
    blocked: state.documentBlocked,
    busy: false,
    reset: vi.fn(),
    limits: { isSuccess: false },
  }),
}))
vi.mock('../use-library', () => ({
  useLibrary: () => ({
    books: [],
    selection: [],
    selectionValid: true,
    query: { isSuccess: true },
    upload: {},
  }),
}))
vi.mock('../use-backend-status', () => ({ useBackendStatus: () => ({ data: { is_busy: false } }) }))
vi.mock('../use-request-progress', () => ({ useRequestProgress: () => ({}) }))
vi.mock('../codex-controls', () => ({ CodexControls: () => null }))
vi.mock('../attachment-composer', () => ({ AttachmentComposer: () => null }))
vi.mock('../library-controls', () => ({ LibraryControls: () => null }))
vi.mock('../ingestion-tasks', () => ({ IngestionTasks: () => null }))
vi.mock('../service-limits', () => ({ ServiceLimits: () => null }))
vi.mock('../composer-hint', () => ({ ComposerHint: () => null }))
vi.mock('@/service/debug', () => ({ stopChatMessageResponding: vi.fn() }))

function choose() {
  render(<LocalMMChat appId="app" />)
  fireEvent.click(screen.getByText('share.localmm.historyTitle'))
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '500' } })
  fireEvent.click(screen.getByRole('button', { name: /share.localmm.historyView/ }))
  fireEvent.click(screen.getByRole('button', { name: 'share.localmm.historyUse' }))
}
beforeEach(() => {
  state.accepted = false
  state.restart.mockClear()
  state.send.mockClear()
  state.documentIds = []
  state.documentBlocked = false
})

it('retains the selected background when async handleSend rejects acceptance', () => {
  choose()
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(screen.getByText('share.localmm.historySelected')).toBeInTheDocument()
})
it('clears the selected background at the actual accepted callback', () => {
  state.accepted = true
  choose()
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(screen.queryByText('share.localmm.historySelected')).not.toBeInTheDocument()
})
it('clears a selection when opening a new chat', () => {
  choose()
  fireEvent.click(screen.getByRole('button', { name: 'share.chat.newChat' }))
  expect(state.restart).toHaveBeenCalledOnce()
  expect(screen.queryByText('share.localmm.historySelected')).not.toBeInTheDocument()
})
it('sends registered ready document IDs alongside the existing textbook selection', () => {
  state.documentIds = ['a'.repeat(32)]
  choose()
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(state.send).toHaveBeenCalledWith(
    expect.objectContaining({
      inputs: expect.objectContaining({
        temporary_document_ids_json: JSON.stringify(state.documentIds),
        book_selections_json: '[]',
      }),
    }),
  )
})
it('blocks even a programmatic send when a temporary document is not ready', () => {
  state.documentBlocked = true
  choose()
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  expect(state.send).not.toHaveBeenCalled()
})
