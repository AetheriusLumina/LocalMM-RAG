import { render, screen } from '@testing-library/react'
import { RequestProgressStatus } from '../request-progress-status'
it('announces the stage without repeatedly announcing elapsed seconds', () => {
  render(
    <RequestProgressStatus
      failed={false}
      progress={{
        state: 'running',
        revision: 1,
        stage: 'local_answer',
        elapsed_seconds: 12,
        partial_draft: null,
      }}
    />,
  )
  expect(screen.getByRole('status')).toHaveTextContent('share.localmm.progressLocal')
  expect(screen.getByRole('status')).not.toHaveTextContent('12s')
  expect(screen.getByText(/12s/)).toHaveAttribute('aria-hidden', 'true')
})
