import { render, screen } from '@testing-library/react'
import Page from '@/app/localmm/history/page'
import common from '@/i18n/en-US/common.json'
import share from '@/i18n/en-US/share.json'

vi.mock('@/service/console/server', () => ({
  getServerConsoleRequestHeaders: async () => new Headers({ cookie: 'fixture' }),
  resolveServerConsoleApiUrl: (path: string) => new URL(path, 'http://fixture.invalid').href,
}))
vi.mock('@/i18n-config/server', () => ({
  getLocaleOnServer: async () => 'en-US',
  getTranslation: async (_locale: string, ns: string) => ({
    t: (select: (labels: Record<string, string>) => string) =>
      select(ns === 'share' ? share : common),
  }),
}))

const app = '00000000-0000-4000-8000-000000000001'
const id = '00000000-0000-4000-8000-000000000002'
const cursor = '00000000-0000-4000-8000-000000000003'
const date = '2026-01-01T12:00:00Z'
beforeEach(() => {
  vi.stubEnv('LOCALMM_APP_ID', app)
  vi.stubEnv('LOCALMM_HISTORY_ENABLED', 'true')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

it('opens only the list and links to an explicitly selected saved conversation', async () => {
  const fetchPage = vi.fn().mockResolvedValue(
    Response.json({
      records: [{ id, created_at: date, name: 'Saved study' }],
      next_cursor: cursor,
    }),
  )
  vi.stubGlobal('fetch', fetchPage)
  render(await Page({ searchParams: Promise.resolve({}) }))
  expect(screen.getByRole('link', { name: 'Saved study' })).toHaveAttribute(
    'href',
    `/localmm/history?conversation=${id}`,
  )
  expect(screen.getByRole('link', { name: 'Next page' })).toHaveAttribute(
    'href',
    `/localmm/history?cursor=${cursor}`,
  )
  expect(fetchPage).toHaveBeenCalledTimes(1)
  expect(fetchPage.mock.calls[0]?.[0].pathname).toBe(`/localmm/apps/${app}/conversations`)
})

it('renders the selected original as text and never requests or attaches old media', async () => {
  const original = '![saved](https://example.invalid/old.png)'
  const fetchPage = vi.fn().mockResolvedValue(
    Response.json({
      records: [{ id, created_at: date, query: 'What did we study?', answer: original }],
      next_cursor: null,
    }),
  )
  vi.stubGlobal('fetch', fetchPage)
  render(await Page({ searchParams: Promise.resolve({ conversation: id, cursor }) }))
  expect(screen.getByText(original)).toBeVisible()
  expect(screen.queryByRole('img')).not.toBeInTheDocument()
  expect(fetchPage).toHaveBeenCalledTimes(1)
  expect(fetchPage.mock.calls[0]?.[0].pathname).toBe(
    `/localmm/apps/${app}/conversations/${id}/messages`,
  )
  expect(fetchPage.mock.calls[0]?.[0].searchParams.get('cursor')).toBe(cursor)
  expect(fetchPage.mock.calls[0]?.[1]).toMatchObject({ cache: 'no-store', redirect: 'error' })
})
