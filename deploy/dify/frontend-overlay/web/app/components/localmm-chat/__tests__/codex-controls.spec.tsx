import type { CodexCatalog } from '../codex-settings'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { CodexControls } from '../codex-controls'
import { buildCodexInputs } from '../codex-settings'
import { useCodexSettings } from '../use-codex-settings'

const catalog: CodexCatalog = {
  source: 'codex_app_server',
  fetched_at: '2026-10-15T00:00:00Z',
  inference_verified: false,
  defaults: { model: 'sol', reasoning_effort: 'ultra' },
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
        { reasoningEffort: 'ultra', description: 'Deep' },
      ],
    },
    {
      id: 'luna',
      model: 'luna',
      displayName: 'Luna',
      isDefault: false,
      inputModalities: ['text', 'image'],
      defaultReasoningEffort: 'medium',
      supportedReasoningEfforts: [
        { reasoningEffort: 'low', description: 'Fast' },
        { reasoningEffort: 'medium', description: 'Balanced' },
      ],
    },
  ],
}

function SettingsHarness() {
  const settings = useCodexSettings()
  const [sent, setSent] = useState('')
  return (
    <>
      <CodexControls settings={settings} />
      <button
        onClick={() =>
          setSent(JSON.stringify(buildCodexInputs({}, settings.selection, settings.allowOnline)))
        }
      >
        Send
      </button>
      <output aria-label="Request inputs">{sent}</output>
    </>
  )
}
function renderSettings() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <SettingsHarness />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('Codex supplementary verification controls', () => {
  it('loads real catalog options and sends only an effort supported by the selected model', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(catalog))))
    const user = userEvent.setup()
    renderSettings()
    const model = await screen.findByRole('combobox', { name: 'share.localmm.model' })
    await waitFor(() => expect(model).toHaveTextContent('Sol'))
    await user.click(model)
    await user.click(await screen.findByRole('option', { name: 'Luna' }))
    expect(screen.getByRole('combobox', { name: 'share.localmm.effort' })).toHaveTextContent(
      'medium',
    )
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByText(/share\.localmm\.catalogReady/)).toBeInTheDocument()
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '{"codex_model":"luna","codex_reasoning_effort":"medium","codex_allow_online":"true"}',
    )
  })

  it('announces a refresh failure instead of presenting old catalog data as current', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(catalog)))
      .mockRejectedValue(new Error('offline'))
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderSettings()
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'share.localmm.model' })).toHaveTextContent(
        'Sol',
      ),
    )
    await user.click(screen.getByRole('button', { name: 'share.localmm.refresh' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('share.localmm.catalogError')
    expect(screen.getByRole('combobox', { name: 'share.localmm.model' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '"codex_allow_online":"false"',
    )
  })

  it('allows a local request without silently enabling Codex when the first catalog fetch fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    const user = userEvent.setup()
    renderSettings()
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '{"codex_allow_online":"false"}',
    )
  })

  it('preserves a removed model until the user explicitly chooses its replacement', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify(catalog)))
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ ...catalog, data: [catalog.data[0]] })),
        ),
    )
    const user = userEvent.setup()
    renderSettings()
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'share.localmm.model' })).toHaveTextContent(
        'Sol',
      ),
    )
    await user.click(screen.getByRole('combobox', { name: 'share.localmm.model' }))
    await user.click(await screen.findByRole('option', { name: 'Luna' }))
    await user.click(screen.getByRole('button', { name: 'share.localmm.refresh' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('share.localmm.selectionInvalid')
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent('"codex_model":"luna"')
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '"codex_allow_online":"false"',
    )
    await user.click(screen.getByRole('combobox', { name: 'share.localmm.model' }))
    await user.click(await screen.findByRole('option', { name: 'Sol' }))
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent('"codex_model":"sol"')
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent('"codex_allow_online":"true"')
  })

  it('preserves a removed effort and disables online use until a supported effort is chosen', async () => {
    const changed = {
      ...catalog,
      data: [
        {
          ...catalog.data[0],
          supportedReasoningEfforts: [{ reasoningEffort: 'low', description: 'Fast' }],
        },
        catalog.data[1],
      ],
    }
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify(catalog)))
        .mockResolvedValueOnce(new Response(JSON.stringify(changed))),
    )
    const user = userEvent.setup()
    renderSettings()
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'share.localmm.effort' })).toHaveTextContent(
        'ultra',
      ),
    )
    await user.click(screen.getByRole('button', { name: 'share.localmm.refresh' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('share.localmm.selectionInvalid')
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '"codex_reasoning_effort":"ultra"',
    )
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '"codex_allow_online":"false"',
    )
    await user.click(screen.getByRole('combobox', { name: 'share.localmm.effort' }))
    await user.click(await screen.findByRole('option', { name: 'low' }))
    await user.click(screen.getByRole('button', { name: 'Send' }))
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent(
      '"codex_reasoning_effort":"low"',
    )
    expect(screen.getByLabelText('Request inputs')).toHaveTextContent('"codex_allow_online":"true"')
  })
})

it('keeps a local-only choice across page remounts even when an online model is available', async () => {
  vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => new Response(JSON.stringify(catalog))))
  const user = userEvent.setup()
  const first = renderSettings()
  const label = '仅本地回答（不调用 Codex）'
  await user.click(screen.getByRole('checkbox', { name: label }))
  first.unmount()
  renderSettings()
  await waitFor(() => expect(screen.getByRole('combobox', { name: 'share.localmm.model' })).toHaveTextContent('Sol'))
  expect(screen.getByRole('checkbox', { name: label })).toBeChecked()
  await user.click(screen.getByText('Send'))
  expect(JSON.parse(screen.getByLabelText('Request inputs').textContent!).codex_allow_online).toBe('false')
  await user.click(screen.getByRole('checkbox', { name: label }))
  await user.click(screen.getByText('Send'))
  expect(JSON.parse(screen.getByLabelText('Request inputs').textContent!).codex_allow_online).toBe('true')
})
