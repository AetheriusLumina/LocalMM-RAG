import { act, render, screen } from '@testing-library/react'
import { ComposerHint } from '../composer-hint'

afterEach(() => vi.useRealTimers())

it('announces a short informational hint and dismisses it after five seconds', async () => {
  vi.useFakeTimers()
  render(<ComposerHint />)
  expect(screen.getByRole('status')).toHaveTextContent('share.localmm.localHint')
  await act(async () => {
    vi.advanceTimersByTime(5000)
  })
  expect(screen.queryByRole('status')).not.toBeInTheDocument()
})
