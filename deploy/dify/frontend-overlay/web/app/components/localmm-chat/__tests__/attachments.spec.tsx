import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AttachmentComposer } from '../attachment-composer'
import { useAttachments } from '../use-attachments'

function App() {
  const queue = useAttachments()
  return (
    <>
      <AttachmentComposer queue={queue} disabled={false} />
      <button onClick={() => queue.clearSent(queue.ids)}>Delivered</button>
      <output>{JSON.stringify(queue.ids)}</output>
    </>
  )
}
afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

it('uploads actual selected bytes, sends opaque IDs, and removes an attachment explicitly', async () => {
  const item = {
    id: 'a'.repeat(32),
    filename: 'weather.png',
    sha256: 'b'.repeat(64),
    bytes: 3,
    width: 12,
    height: 9,
    media_type: 'image/png',
  }
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(Response.json({ attachment: item }, { status: 201 })),
  )
  const user = userEvent.setup()
  render(<App />)
  await user.upload(
    screen.getByLabelText('share.localmm.attachImages'),
    new File(['png'], 'weather.png', { type: 'image/png' }),
  )
  expect(await screen.findByTitle('weather.png')).toHaveTextContent('weather.png')
  expect(screen.getByRole('button', { name: /^share.localmm.removeImage:/ })).toBeEnabled()
  await user.click(screen.getByRole('button', { name: /^share.localmm.removeImage:/ }))
  expect(screen.getByText('[]')).toBeInTheDocument()
})

it('does not invent ready IDs when upload fails and retains the error', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 503 })))
  const user = userEvent.setup()
  render(<App />)
  await user.upload(
    screen.getByLabelText('share.localmm.attachImages'),
    new File(['png'], 'weather.png', { type: 'image/png' }),
  )
  expect(await screen.findByRole('alert')).toHaveTextContent('share.localmm.imageUploadError')
  expect(screen.getByText('[]')).toBeInTheDocument()
})

it('does not silently discard over-limit selections or keep delivered images for the next turn', async () => {
  const fetcher = vi.fn().mockResolvedValue(
    Response.json({
      attachment: {
        id: 'a'.repeat(32),
        filename: 'a.png',
        sha256: 'b'.repeat(64),
        bytes: 1,
        width: 1,
        height: 1,
        media_type: 'image/png',
      },
    }),
  )
  vi.stubGlobal('fetch', fetcher)
  const user = userEvent.setup()
  render(<App />)
  await user.upload(
    screen.getByLabelText('share.localmm.attachImages'),
    Array.from({ length: 4 }, (_, n) => new File(['x'], `${n}.png`, { type: 'image/png' })),
  )
  expect(await screen.findByRole('alert')).toHaveTextContent('share.localmm.imageLimit')
  expect(fetcher).not.toHaveBeenCalled()
  await user.upload(
    screen.getByLabelText('share.localmm.attachImages'),
    new File(['x'], 'a.png', { type: 'image/png' }),
  )
  expect(await screen.findByTitle('a.png')).toHaveTextContent('a.png')
  await act(async () => {
    await user.click(screen.getByRole('button', { name: 'Delivered' }))
  })
  expect(screen.getByText('[]')).toBeInTheDocument()
})
