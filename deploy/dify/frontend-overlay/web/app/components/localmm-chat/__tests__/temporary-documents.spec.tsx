import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TemporaryDocumentComposer } from '../temporary-document-composer'
import { useTemporaryDocuments } from '../use-temporary-documents'

function Harness() {
  const documents = useTemporaryDocuments()
  return (
    <>
      <TemporaryDocumentComposer documents={documents} disabled={false} />
      <button disabled={documents.blocked}>Send</button>
      <output>{JSON.stringify(documents.ids)}</output>
    </>
  )
}

describe('temporary document learning queue', () => {
  let stage: 'queued' | 'ready' | 'failed'
  let uploads: number
  let failStatus: boolean
  let statusCalls: number
  let firstFailure: number
  beforeEach(() => {
    stage = 'queued'
    uploads = 0
    failStatus = false
    statusCalls = 0
    firstFailure = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_input: string, init?: RequestInit) => {
        if (init?.method === 'POST') {
          uploads++
          return Response.json(
            {
              document: {
                id: 'a'.repeat(32),
                filename: 'lesson.md',
                stage,
                source_scope: 'temporary_document',
              },
            },
            { status: 201 },
          )
        }
        if (String(_input).endsWith('temporary-documents'))
          return Response.json({
            limits: {
              max_documents: 3,
              max_pdf_bytes: 209715200,
              max_native_bytes: 33554432,
              supported_extensions: ['pdf', 'docx', 'md'],
            },
          })
        statusCalls++
        if (firstFailure && statusCalls === 1) return Response.json({}, { status: firstFailure })
        if (failStatus) return Response.json({}, { status: 503 })
        return Response.json({
          document: {
            id: 'a'.repeat(32),
            filename: 'lesson.md',
            stage,
            source_scope: 'temporary_document',
          },
        })
      }),
    )
  })
  afterEach(() => vi.unstubAllGlobals())
  function start() {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    render(
      <QueryClientProvider client={client}>
        <Harness />
      </QueryClientProvider>,
    )
    return client
  }

  it('keeps sending available when the document picker returns an empty selection', async () => {
    const client = start()
    const picker = await screen.findByLabelText('本场临时文档')
    fireEvent.change(picker, { target: { files: [] } })
    expect(client.getMutationCache().getAll()).toHaveLength(0)
    expect(screen.getByText('Send')).toBeEnabled()
    expect(uploads).toBe(0)
  })

  it('waits for verified ready state and then supplies only the opaque document ID', async () => {
    const user = userEvent.setup()
    const client = start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(
      screen.getByLabelText('本场临时文档'),
      new File(['# Owned lesson'], 'lesson.md'),
    )
    await screen.findByText('lesson.md')
    expect(screen.getByText('Send')).toBeDisabled()
    stage = 'ready'
    await client.invalidateQueries({ queryKey: ['localmm', 'temporary-document'] })
    await waitFor(() => expect(screen.getByText('Send')).toBeEnabled())
    expect(screen.getByText(JSON.stringify(['a'.repeat(32)]))).toBeInTheDocument()
    expect(uploads).toBe(1)
  })

  it('refuses CSV in the temporary entry without widening retained library formats', async () => {
    const user = userEvent.setup({ applyAccept: false })
    start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(screen.getByLabelText('本场临时文档'), new File(['a,b'], 'measurements.csv'))
    await screen.findByRole('alert')
    expect(uploads).toBe(0)
  })

  it('recovers a transient status error without re-uploading or sending early', async () => {
    firstFailure = 503
    const user = userEvent.setup()
    start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(screen.getByLabelText('本场临时文档'), new File(['# A'], 'lesson.md'))
    await waitFor(() => expect(statusCalls).toBe(1))
    expect(screen.getByText('Send')).toBeDisabled()
    stage = 'ready'
    await waitFor(() => expect(screen.getByText('Send')).toBeEnabled(), { timeout: 2500 })
    expect(statusCalls).toBe(2)
    expect(uploads).toBe(1)
  })

  it('does not retry a permission failure or trust the upload as proof of readiness', async () => {
    firstFailure = 403
    const user = userEvent.setup()
    start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(screen.getByLabelText('本场临时文档'), new File(['# A'], 'lesson.md'))
    await screen.findByText('重读文档状态')
    expect(screen.getByText('Send')).toBeDisabled()
    expect(statusCalls).toBe(1)
  })

  it('allows explicitly removing an attachment whose pending status became unavailable', async () => {
    failStatus = true
    const user = userEvent.setup()
    start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(
      screen.getByLabelText('本场临时文档'),
      new File(['# Owned lesson'], 'lesson.md'),
    )
    await screen.findByText('重读文档状态', {}, { timeout: 3500 })
    expect(statusCalls).toBe(3)
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled()
    const remove = screen.getByLabelText('移除本场文档 lesson.md')
    expect(remove).toBeEnabled()
    await user.click(remove)
    expect(screen.getByRole('button', { name: 'Send' })).toBeEnabled()
  })

  it('keeps a failed attachment visible and blocks sending until explicitly removed', async () => {
    stage = 'failed'
    const user = userEvent.setup()
    start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(
      screen.getByLabelText('本场临时文档'),
      new File(['# Owned lesson'], 'lesson.md'),
    )
    await screen.findByText('lesson.md')
    expect(screen.getByText('Send')).toBeDisabled()
    await user.click(screen.getByLabelText('移除本场文档 lesson.md'))
    expect(screen.getByText('Send')).toBeEnabled()
    expect(screen.queryByText('lesson.md')).not.toBeInTheDocument()
  })

  it('does not silently send a partially uploaded batch after the later file fails', async () => {
    stage = 'ready'
    const original = globalThis.fetch
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: string, init?: RequestInit) => {
        if (init?.method === 'POST' && uploads === 1) return Response.json({}, { status: 503 })
        return original(input, init)
      }),
    )
    const user = userEvent.setup()
    start()
    await waitFor(() => expect(screen.getByLabelText('本场临时文档')).toBeEnabled())
    await user.upload(screen.getByLabelText('本场临时文档'), [
      new File(['# One'], 'lesson.md'),
      new File(['# Two'], 'second.md'),
    ])
    await screen.findByRole('alert')
    expect(screen.getByText('lesson.md')).toBeInTheDocument()
    expect(screen.getByText('Send')).toBeDisabled()
    await user.click(screen.getByText('仅使用已上传文档'))
    expect(screen.getByText('Send')).toBeEnabled()
  })
})
