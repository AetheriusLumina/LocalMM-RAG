import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { LearningNoteDetail } from '../learning-note-detail'
vi.mock('@/app/components/base/markdown', () => ({
  Markdown: ({ content }: { content: string }) => <div>{content}</div>,
}))
const id = 'a'.repeat(32)
const owner = '11111111-1111-4111-8111-111111111111'
const note = {
  owner_id: owner,
  note_id: id,
  question: 'What is warm advection?',
  markdown: 'Original draft [E1]',
  state: 'draft',
  review: { revision: 0, status: 'active', events: [] },
}
function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <LearningNoteDetail noteId={id} />
    </QueryClientProvider>,
  )
}
afterEach(() => vi.unstubAllGlobals())
it('prevents editing the submitted comment until its save settles', async () => {
  let finish!: (response: Response) => void
  const pending = new Promise<Response>((resolve) => {
    finish = resolve
  })
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json(note)).mockReturnValueOnce(pending)
  vi.stubGlobal('fetch', fetcher)
  show()
  await screen.findByText('What is warm advection?')
  fireEvent.change(screen.getByLabelText('纠错或撤回说明'), {
    target: { value: 'Submitted explanation' },
  })
  fireEvent.click(screen.getByRole('button', { name: '标记有误' }))
  expect(screen.getByLabelText('纠错或撤回说明')).toBeDisabled()
  finish(Response.json(note))
  await waitFor(() => expect(screen.getByLabelText('纠错或撤回说明')).not.toBeDisabled())
})
it('revalidates sources on every subsequent explicit check', async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json(note))
    .mockResolvedValueOnce(Response.json({ owner_id: owner, note_id: id, sources: [] }))
    .mockResolvedValueOnce(Response.json({}, { status: 400 }))
  vi.stubGlobal('fetch', fetcher)
  show()
  await screen.findByText('What is warm advection?')
  fireEvent.click(screen.getByRole('button', { name: '核对原文' }))
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(screen.getByRole('button', { name: '核对原文' })).not.toBeDisabled())
  fireEvent.click(screen.getByRole('button', { name: '核对原文' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('原文未能读取')
  expect(fetcher).toHaveBeenCalledTimes(3)
})
it('loads a draft without automatically fetching source text or invoking models', async () => {
  const fetcher = vi.fn().mockImplementation(async () => Response.json(note))
  vi.stubGlobal('fetch', fetcher)
  show()
  expect(await screen.findByText('What is warm advection?')).toBeInTheDocument()
  expect(screen.getByText('Original draft [E1]')).toBeInTheDocument()
  expect(fetcher).toHaveBeenCalledTimes(1)
  expect(screen.getByRole('link', { name: '下载 Markdown' })).toHaveAttribute(
    'href',
    `/localmm/api/learning-notes/${id}`,
  )
})
it('shows the study excerpt and keeps the complete draft accessible', async () => {
  const fetcher = vi.fn().mockResolvedValue(
    Response.json({
      ...note,
      study_excerpt: '1003.5 hPa, with the neighboring pressure condition [E1].',
    }),
  )
  vi.stubGlobal('fetch', fetcher)
  show()
  expect(await screen.findByRole('heading', { name: '复习提要' })).toBeInTheDocument()
  expect(screen.getByText(/1003.5 hPa/)).toBeVisible()
  expect(screen.getByText('Original draft [E1]')).not.toBeVisible()
  fireEvent.click(screen.getByText('展开完整草稿'))
  expect(screen.getByText('Original draft [E1]')).toBeVisible()
  expect(fetcher).toHaveBeenCalledTimes(1)
})
it('does not highlight a study excerpt for a withdrawn note', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      Response.json({
        ...note,
        study_excerpt: 'Withdrawn excerpt [E1].',
        review: { revision: 1, status: 'withdrawn', events: [] },
      }),
    ),
  )
  show()
  expect(await screen.findByText('Original draft [E1]')).toBeVisible()
  expect(screen.queryByRole('heading', { name: '复习提要' })).not.toBeInTheDocument()
})
it('reads registered originals only on demand', async () => {
  const fetcher = vi.fn().mockImplementation(async (url: string) =>
    Response.json(
      url.endsWith('/sources')
        ? {
            owner_id: owner,
            note_id: id,
            sources: [
              {
                chunk_id: 'fixture',
                book_title: 'Fixture book',
                pdf_pages: [2, 2],
                text: 'Registered original text',
              },
            ],
          }
        : note,
    ),
  )
  vi.stubGlobal('fetch', fetcher)
  show()
  await screen.findByText('What is warm advection?')
  fireEvent.click(screen.getByRole('button', { name: '核对原文' }))
  expect(await screen.findByText('Registered original text')).toBeInTheDocument()
  expect(fetcher).toHaveBeenCalledTimes(2)
})
it('labels generated Word and Markdown source pages as unverified candidates', async () => {
  const fetcher = vi.fn().mockImplementation(async (url: string) =>
    Response.json(
      url.endsWith('/sources')
        ? {
            owner_id: owner,
            note_id: id,
            sources: [
              {
                chunk_id: 'native-fixture',
                book_title: 'Native fixture',
                pdf_pages: [1, 3],
                candidate_pdf_pages: [1, 3],
                locator_kind: 'rendered_pdf_candidates',
                text: 'Native content; page placement is unverified',
              },
            ],
          }
        : note,
    ),
  )
  vi.stubGlobal('fetch', fetcher)
  show()
  await screen.findByText('What is warm advection?')
  fireEvent.click(screen.getByRole('button', { name: '核对原文' }))
  expect(await screen.findByText(/生成PDF候选页（待核验）/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: /Native fixture/ })).toHaveTextContent('1、3')
})
it('stores an explicit unverified correction and updates visible withdrawal status', async () => {
  const changed = {
    ...note,
    review: {
      revision: 1,
      status: 'flagged',
      events: [{ revision: 1, note_id: id, action: 'flag', comment: 'Check sign', created: 1 }],
    },
  }
  const fetcher = vi
    .fn()
    .mockImplementation(async (_url, init) =>
      Response.json(init?.method === 'POST' ? changed : note),
    )
  vi.stubGlobal('fetch', fetcher)
  show()
  await screen.findByText('What is warm advection?')
  fireEvent.change(screen.getByLabelText('纠错或撤回说明'), { target: { value: 'Check sign' } })
  fireEvent.click(screen.getByRole('button', { name: '标记有误' }))
  expect(await screen.findByText(/已标记待纠错，暂停推荐/)).toBeInTheDocument()
  const body = JSON.parse(String(fetcher.mock.calls[1]?.[1]?.body))
  expect(body).toMatchObject({ action: 'flag', comment: 'Check sign', expected_revision: 0 })
  expect(body).not.toHaveProperty('owner_id')
  expect(body.request_id).toMatch(/^[0-9a-f]{32}$/)
})
it('keeps text and retry identity after a failed write', async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(Response.json(note))
    .mockResolvedValueOnce(Response.json({}, { status: 503 }))
    .mockResolvedValue(Response.json(note))
  vi.stubGlobal('fetch', fetcher)
  show()
  await screen.findByText('What is warm advection?')
  fireEvent.change(screen.getByLabelText('纠错或撤回说明'), {
    target: { value: 'Keep this explanation' },
  })
  fireEvent.click(screen.getByRole('button', { name: '撤回推荐' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('保存失败')
  expect(screen.getByLabelText('纠错或撤回说明')).toHaveValue('Keep this explanation')
  fireEvent.click(screen.getByRole('button', { name: '撤回推荐' }))
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(3))
  expect(JSON.parse(String(fetcher.mock.calls[1]?.[1]?.body)).request_id).toBe(
    JSON.parse(String(fetcher.mock.calls[2]?.[1]?.body)).request_id,
  )
})
it('shows login errors without presenting stale note content', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({}, { status: 401 })))
  show()
  expect(await screen.findByRole('alert')).toHaveTextContent('登录')
  expect(screen.queryByText('Original draft [E1]')).not.toBeInTheDocument()
})
