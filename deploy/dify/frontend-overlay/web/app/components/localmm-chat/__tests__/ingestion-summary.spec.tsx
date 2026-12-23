import type { IngestionTask } from '../library-contract'
import type { LibraryState } from '../use-library'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { IngestionTasks } from '../ingestion-tasks'

const failed = {
  task_id: 'a'.repeat(32),
  upload_id: 'b'.repeat(32),
  library_id: 'default',
  title: '教材',
  filename: 'book.pdf',
  stage: 'failed',
  attempt: 1,
  parent_task_id: null,
  created_at: '2026-10-18T00:00:00Z',
  updated_at: '2026-10-18T00:00:00Z',
  error_code: 'parse_failed',
  error_message: '历史失败',
  book_id: null,
  version: null,
} satisfies IngestionTask
const ready = {
  ...failed,
  task_id: 'c'.repeat(32),
  parent_task_id: failed.task_id,
  created_at: '2026-10-19T00:00:00Z',
  updated_at: '2026-10-19T00:00:00Z',
  stage: 'ready',
  attempt: 2,
  error_code: null,
  error_message: null,
  book_id: 'book',
  version: 'v1',
} satisfies IngestionTask

function show(tasks: IngestionTask[]) {
  const retry = vi.fn()
  const library = {
    query: { data: { tasks } },
    books: [],
    retry: { mutate: retry, isPending: false, isError: false },
  } as unknown as LibraryState
  render(<IngestionTasks library={library} />)
  return retry
}

it('shows a recovered import as ready and keeps its failed attempt in history without another retry', async () => {
  const user = userEvent.setup()
  show([failed, ready])
  await user.click(screen.getByText(/share.localmm.importTasks/))
  expect(screen.getByText('share.localmm.stageReady')).toBeVisible()
  expect(
    screen.queryByRole('button', { name: 'share.localmm.retryImport' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByText(/share.localmm.importHistory/))
  expect(screen.getByText('share.localmm.stageFailed')).toBeVisible()
  expect(
    screen.queryByRole('button', { name: 'share.localmm.retryImport' }),
  ).not.toBeInTheDocument()
})

it('retains an actionable retry for the latest actual failure', async () => {
  const user = userEvent.setup()
  const retry = show([failed])
  await user.click(screen.getByText(/share.localmm.importTasks/))
  await user.click(screen.getByRole('button', { name: 'share.localmm.retryImport' }))
  expect(retry).toHaveBeenCalledWith(failed.task_id)
})
