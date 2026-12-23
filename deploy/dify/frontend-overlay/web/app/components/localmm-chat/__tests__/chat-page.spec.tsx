import type { ChatProps } from '@/app/components/base/chat/chat'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import WorkflowProcessItem from '@/app/components/base/chat/chat/answer/workflow-process'
// oxlint-disable-next-line no-restricted-imports -- Existing useChat owns this legacy SSE boundary; intercept only transport in this integration test.
import { ssePost } from '@/service/base'
import LocalMMChat from '..'

vi.mock('@/service/base', () => ({ sseGet: vi.fn(), ssePost: vi.fn() }))
vi.mock('@/service/debug', () => ({
  stopChatMessageResponding: vi.fn().mockResolvedValue(undefined),
}))
vi.mock('@/next/navigation', () => ({ useParams: () => ({}), usePathname: () => '/localmm/chat' }))
vi.mock('@/hooks/use-timestamp', () => ({ default: () => ({ formatTime: () => '10:00 AM' }) }))
vi.mock('@/app/components/base/audio-btn/audio.player.manager', () => ({
  AudioPlayerManager: { getInstance: () => ({ getAudioPlayer: vi.fn(), resetMsgId: vi.fn() }) },
}))
// Keep the real request/event owner and workflow badge; only the composer boundary is simplified.
vi.mock('@/app/components/base/chat/chat', () => ({
  default: function ChatBoundary(props: ChatProps) {
    const [query, setQuery] = useState('What is force?')
    return (
      <>
        <label>
          Question
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            disabled={props.inputDisabled}
          />
        </label>
        <button disabled={props.inputDisabled} onClick={() => props.onSend?.(query)}>
          Ask
        </button>
        {props.composerToolbar}
        {props.composerFooter}
        {props.chatList.map((item) => (
          <div key={item.id}>
            <p>{item.content}</p>
            {item.workflowProcess && <WorkflowProcessItem data={item.workflowProcess} />}
          </div>
        ))}
      </>
    )
  },
}))

const catalog = {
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
      defaultReasoningEffort: 'low',
      supportedReasoningEfforts: [
        { reasoningEffort: 'low', description: 'Fast' },
        { reasoningEffort: 'medium', description: 'Balanced' },
      ],
    },
  ],
}
let backendBusy = true
let statusFails = false
let cancelFails = false
let progressDraft: string | null = null
let progressFails = false
let callbacks: NonNullable<Parameters<typeof ssePost>[2]>

function renderChat() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <LocalMMChat appId="localmm-app" />
    </QueryClientProvider>,
  )
  return { ...view, queryClient }
}

async function beginResponse(messageId = 'message-1') {
  await act(async () => {
    callbacks.onWorkflowStarted?.({
      workflow_run_id: 'run-1',
      task_id: 'task-1',
      conversation_id: 'conversation-1',
      message_id: messageId,
      event: 'workflow_started',
      data: { id: 'run-1', workflow_id: 'workflow-1', created_at: 1 },
    })
  })
}

beforeEach(() => {
  vi.clearAllMocks()
  backendBusy = true
  statusFails = false
  cancelFails = false
  progressDraft = null
  progressFails = false
  vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
    callbacks = options ?? {}
  })
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      if (url.endsWith('/chat/progress')) {
        if (progressFails) throw new Error('Progress timeout')
        return Response.json({
          state: 'running',
          stage: 'online_review',
          revision: 2,
          elapsed_seconds: 5,
          partial_draft: progressDraft
            ? { kind: 'unverified_local_draft', text: progressDraft }
            : null,
        })
      }
      if (url.endsWith('/chat/cancel')) {
        if (cancelFails) throw new Error('Cancellation unavailable')
        return Response.json({ status: 'cancel_requested' })
      }
      if (url.includes('/chat-attachments?'))
        return Response.json(
          {
            attachment: {
              id: 'a'.repeat(32),
              filename: 'weather.png',
              sha256: 'b'.repeat(64),
              bytes: 3,
              width: 12,
              height: 9,
              media_type: 'image/png',
            },
          },
          { status: 201 },
        )
      if (url.endsWith('/library'))
        return new Response(
          JSON.stringify({
            books: [],
            tasks: [],
            limits: { max_upload_bytes: 209715200, supported_extensions: ['pdf'] },
          }),
        )
      if (url.endsWith('/status')) {
        if (statusFails) throw new Error('Backend status unavailable')
        return new Response(JSON.stringify({ status: 'ready', is_busy: backendBusy }))
      }
      return new Response(JSON.stringify(catalog))
    }),
  )
})

it.each([false, true])(
  'shows a labelled draft without storing it as history, then lets the final SSE answer replace it (poll failure: %s)',
  async (pollFailure) => {
    progressDraft = '待核验草稿 [E1]'
    const user = userEvent.setup()
    const { queryClient } = renderChat()
    await user.click(screen.getByRole('button', { name: 'share.localmm.answerOptions' }))
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'share.localmm.effort' })).toHaveTextContent(
        'medium',
      ),
    )
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await beginResponse()
    await waitFor(() => expect(screen.getByText('待核验草稿 [E1]')).toBeInTheDocument())
    if (pollFailure) {
      progressFails = true
      await act(async () => {
        await queryClient.invalidateQueries({ queryKey: ['localmm', 'request-progress'] })
      })
      await screen.findByText('share.localmm.progressUnavailable')
      expect(screen.queryByText('待核验草稿 [E1]')).not.toBeInTheDocument()
      expect(ssePost).toHaveBeenCalledTimes(1)
    }
    await act(async () => {
      callbacks.onData?.('最终答复\n\n<!-- localmm-delivery:v1:partial -->', false, {
        messageId: 'message-1',
        conversationId: 'conversation-1',
        taskId: 'task-1',
      })
      callbacks.onWorkflowFinished?.({
        data: { id: 'run-1', status: 'succeeded', outputs: {} },
      } as never)
      await callbacks.onCompleted?.()
    })
    expect(screen.queryByText('待核验草稿 [E1]')).not.toBeInTheDocument()
    expect(screen.getByText(/最终答复/)).toBeInTheDocument()
    await user.clear(screen.getByRole('textbox', { name: 'Question' }))
    await user.type(screen.getByRole('textbox', { name: 'Question' }), '追问')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    const payload = vi.mocked(ssePost).mock.calls.at(-1)?.[1].body as {
      inputs: { conversation_context_json: string }
    }
    expect(payload.inputs.conversation_context_json).not.toContain('待核验草稿')
    expect(payload.inputs.conversation_context_json).toContain('最终答复')
  },
)
afterEach(() => {
  vi.unstubAllGlobals()
})

it('sends current per-turn settings through the real authenticated SSE request owner', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'share.localmm.answerOptions' }))
  await waitFor(() =>
    expect(screen.getByRole('combobox', { name: 'share.localmm.effort' })).toHaveTextContent(
      'medium',
    ),
  )
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    '/apps/localmm-app/advanced-chat/workflows/draft/run',
    expect.objectContaining({
      body: expect.objectContaining({
        query: 'What is force?',
        inputs: {
          book_selections_json: '[]',
          request_control_json: expect.any(String),
          codex_model: 'sol',
          codex_reasoning_effort: 'medium',
          codex_allow_online: 'true',
        },
      }),
    }),
    expect.objectContaining({ isPublicAPI: false }),
  )
  await beginResponse()
  await act(async () => {
    await callbacks.onCompleted?.()
  })
  if (!screen.queryByRole('combobox', { name: 'share.localmm.effort' }))
    await user.click(screen.getByRole('button', { name: 'share.localmm.answerOptions' }))
  await user.click(screen.getByRole('combobox', { name: 'share.localmm.effort' }))
  await user.click(await screen.findByRole('option', { name: 'low' }))
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({
      body: expect.objectContaining({
        conversation_id: 'conversation-1',
        inputs: {
          book_selections_json: '[]',
          request_control_json: expect.any(String),
          codex_model: 'sol',
          codex_reasoning_effort: 'low',
          codex_allow_online: 'true',
          // The prior empty response cannot supply intent, but its omitted
          // pair must remain visible to the bounded history contract.
          conversation_context_json: JSON.stringify({ messages: [], omitted_messages: 2 }),
        },
      }),
    }),
    expect.any(Object),
  )
})

it('carries an explicitly selected old text turn through the existing SSE intent contract and clears it on acceptance', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'share.localmm.answerOptions' }))
  await waitFor(() =>
    expect(screen.getByRole('combobox', { name: 'share.localmm.effort' })).toHaveTextContent(
      'medium',
    ),
  )
  for (let index = 0; index < 6; index++) {
    await user.clear(screen.getByRole('textbox', { name: 'Question' }))
    await user.type(
      screen.getByRole('textbox', { name: 'Question' }),
      index === 0 ? 'Earlier 500 hPa' : `Topic ${index}`,
    )
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await beginResponse(`message-${index}`)
    await act(async () => {
      callbacks.onData?.(`Prior answer ${index}\n\n<!-- localmm-delivery:v1:partial -->`, false, {
        conversationId: 'conversation-1',
        messageId: `message-${index}`,
        taskId: `task-${index}`,
      })
      callbacks.onWorkflowFinished?.({
        data: { id: 'run-1', status: 'succeeded', outputs: {} },
      } as never)
      await callbacks.onCompleted?.()
    })
  }
  await user.click(screen.getByText('share.localmm.historyTitle'))
  await user.type(screen.getByRole('searchbox'), '500')
  await user.click(screen.getByRole('button', { name: /share.localmm.historyView/ }))
  await user.click(screen.getByRole('button', { name: 'share.localmm.historyUse' }))
  expect(screen.getAllByText('share.localmm.historySelected').length).toBeGreaterThan(0)
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const sent = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as {
    inputs: { conversation_context_json: string }
  }
  const context = JSON.parse(sent.inputs.conversation_context_json)
  expect(context.messages[0]).toEqual({ role: 'user', content: 'Earlier 500 hPa' })
  expect(context.focus_pair).toBe(0)
  expect(context.messages).toHaveLength(8)
  expect(screen.queryByText('share.localmm.historySelected')).not.toBeInTheDocument()
})

it('keeps sending and new chat blocked after stopping display until the backend reports idle', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const sent = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as { inputs: Record<string, string> }
  const control = JSON.parse(sent.inputs.request_control_json ?? '')
  expect(control.request_id).toMatch(/^[0-9a-f]{32}$/)
  expect(control.cancel_token).toMatch(/^[0-9a-f]{64}$/)
  await beginResponse()
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  expect(fetch).toHaveBeenCalledWith(
    expect.stringContaining('/localmm/api/chat/cancel'),
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify(control),
      credentials: 'same-origin',
    }),
  )
  expect(await screen.findByText('share.localmm.backendBusy')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'share.chat.newChat' })).toBeDisabled()
  backendBusy = false
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryStatus' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({
      body: expect.objectContaining({ conversation_id: 'conversation-1' }),
    }),
    expect.any(Object),
  )
})

it('keeps an early-stop capability blocked until cancellation is acknowledged, even if backend is idle', async () => {
  const user = userEvent.setup()
  backendBusy = false
  cancelFails = true
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const sent = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as { inputs: Record<string, string> }
  const originalControl = sent.inputs.request_control_json
  // Do not emit workflow_started: there is no Dify task ID to stop yet.
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  expect(await screen.findByText('share.localmm.cancelUnconfirmed')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'share.chat.newChat' })).toBeDisabled()
  cancelFails = false
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryCancel' }))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled())
  const cancels = vi
    .mocked(fetch)
    .mock.calls.filter(([url]) => String(url).endsWith('/chat/cancel'))
  expect(cancels).toHaveLength(2)
  expect(cancels.map(([, init]) => init?.body)).toEqual([originalControl, originalControl])
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const next = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as { inputs: Record<string, string> }
  expect(next.inputs.request_control_json).not.toBe(originalControl)
})

it('rejects late content from the stopped stream before it can replace the placeholder identity', async () => {
  const user = userEvent.setup()
  backendBusy = false
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const oldCallbacks = callbacks
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  await act(async () => {
    oldCallbacks.onData?.('cancelled partial claim', true, {
      conversationId: 'old-conversation',
      messageId: 'late-old-id',
      taskId: 'old-task',
    })
  })
  expect(screen.queryByText('cancelled partial claim')).not.toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled())
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const next = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as { inputs: Record<string, string> }
  expect(next.inputs.conversation_context_json ?? '').not.toContain('cancelled partial claim')
})

it('does not replace an active cancellation capability when an overlapping send is rejected', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const original = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as {
    inputs: Record<string, string>
  }
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenCalledTimes(1)
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  expect(fetch).toHaveBeenCalledWith(
    expect.stringContaining('/chat/cancel'),
    expect.objectContaining({ body: original.inputs.request_control_json }),
  )
})

it('does not infer idle after a status failure and supports an explicit retry', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  await beginResponse()
  statusFails = true
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('share.localmm.statusError')
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  statusFails = false
  backendBusy = false
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryStatus' }))
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'share.chat.newChat' })).toBeEnabled(),
  )
  await user.click(screen.getByRole('button', { name: 'share.chat.newChat' }))
  expect(screen.queryByText('What is force?')).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({ body: expect.objectContaining({ conversation_id: '' }) }),
    expect.any(Object),
  )
})

it('removes the stopped message running badge while keeping backend guarding and the next run active', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  await beginResponse()
  await act(async () => {
    callbacks.onData?.('已接收的回答与来源线索', false, {
      conversationId: 'conversation-1',
      messageId: 'message-1',
      taskId: 'task-1',
    })
  })
  expect(
    screen.getByRole('img', { name: 'workflow.common.workflowProcessRunning' }),
  ).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  expect(await screen.findByText('share.localmm.backendBusy')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  expect(
    screen.queryByRole('img', { name: 'workflow.common.workflowProcessRunning' }),
  ).not.toBeInTheDocument()
  expect(screen.getByText('已接收的回答与来源线索')).toBeInTheDocument()
  // A stopped display is neither a successful run nor confirmed backend cancellation.
  expect(
    screen.queryByRole('img', { name: 'workflow.common.workflowProcessSucceeded' }),
  ).not.toBeInTheDocument()
  expect(
    screen.queryByRole('img', { name: 'workflow.common.workflowProcessFailed' }),
  ).not.toBeInTheDocument()
  backendBusy = false
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryStatus' }))
  expect(await screen.findByText('share.localmm.backendIdle')).toBeInTheDocument()
  expect(
    screen.queryByRole('img', { name: 'workflow.common.workflowProcessRunning' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  await beginResponse('message-2')
  expect(
    screen.getAllByRole('img', { name: 'workflow.common.workflowProcessRunning' }),
  ).toHaveLength(1)
  expect(screen.getByText('已接收的回答与来源线索')).toBeInTheDocument()
})

it('passes current image IDs to Dify and retains retry access without silently attaching them to later turns', async () => {
  const user = userEvent.setup()
  renderChat()
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled())
  await user.upload(
    screen.getByLabelText('share.localmm.attachImages'),
    new File(['png'], 'weather.png', { type: 'image/png' }),
  )
  await screen.findByText('weather.png')
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  expect(ssePost).toHaveBeenLastCalledWith(
    expect.any(String),
    expect.objectContaining({
      body: expect.objectContaining({
        inputs: expect.objectContaining({ attachment_ids_json: JSON.stringify(['a'.repeat(32)]) }),
      }),
    }),
    expect.any(Object),
  )
  await beginResponse()
  await act(async () => {
    callbacks.onData?.('已核验的图像解释。\n\n<!-- localmm-delivery:v1:partial -->', false, {
      conversationId: 'conversation-1',
      messageId: 'message-1',
      taskId: 'task-1',
    })
  })
  await act(async () => {
    await callbacks.onCompleted?.()
  })
  expect(screen.getByRole('button', { name: 'share.localmm.restoreImages' })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  const latest = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as {
    inputs: Record<string, string>
  }
  expect(latest.inputs).not.toHaveProperty('attachment_ids_json')
})

it.each(['error', 'insufficient', 'clarify'])(
  'retains current image IDs when a successful workflow delivers backend %s',
  async (status) => {
    const user = userEvent.setup()
    renderChat()
    await waitFor(() => expect(screen.getByRole('button', { name: 'Ask' })).toBeEnabled())
    await user.upload(
      screen.getByLabelText('share.localmm.attachImages'),
      new File(['png'], 'weather.png', { type: 'image/png' }),
    )
    await screen.findByTitle('weather.png')
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    await beginResponse()
    await act(async () => {
      callbacks.onData?.(`图片未完成分析。\n\n<!-- localmm-delivery:v1:${status} -->`, false, {
        conversationId: 'conversation-1',
        messageId: 'message-1',
        taskId: 'task-1',
      })
      await callbacks.onCompleted?.()
    })
    expect(screen.getByTitle('weather.png')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Ask' }))
    const latest = vi.mocked(ssePost).mock.calls.at(-1)?.[1]?.body as {
      inputs: Record<string, string>
    }
    expect(latest.inputs.attachment_ids_json).toBe(JSON.stringify(['a'.repeat(32)]))
  },
)

it('preserves a completed workflow badge when a later answer display is stopped', async () => {
  const user = userEvent.setup()
  renderChat()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  await beginResponse()
  await act(async () => {
    callbacks.onWorkflowFinished?.({
      workflow_run_id: 'run-1',
      task_id: 'task-1',
      event: 'workflow_finished',
      data: {
        id: 'run-1',
        workflow_id: 'workflow-1',
        status: 'succeeded',
        outputs: {},
        error: '',
        elapsed_time: 1,
        total_tokens: 0,
        total_steps: 0,
        created_at: 1,
        created_by: { id: 'user-1', name: 'Local user', email: '' },
        finished_at: 2,
      },
    })
    await callbacks.onCompleted?.()
  })
  expect(
    screen.getByRole('img', { name: 'workflow.common.workflowProcessSucceeded' }),
  ).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ask' }))
  await beginResponse('message-2')
  await user.click(screen.getByRole('button', { name: 'share.localmm.stopDisplay' }))
  expect(
    screen.getByRole('img', { name: 'workflow.common.workflowProcessSucceeded' }),
  ).toBeInTheDocument()
  expect(
    screen.queryByRole('img', { name: 'workflow.common.workflowProcessRunning' }),
  ).not.toBeInTheDocument()
})
