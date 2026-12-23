import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppearancePicker } from '../appearance'
import { useChatPalette } from '../use-chat-palette'

function Fixture() {
  const { palette, setPalette } = useChatPalette()
  return (
    <>
      <output>{palette}</output>
      <AppearancePicker palette={palette} onChange={setPalette} />
    </>
  )
}

afterEach(() => {
  localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
})

it('follows the system before first choice and restores an explicit choice after remount', async () => {
  document.documentElement.dataset.theme = 'dark'
  const view = render(<Fixture />)
  expect(screen.getByText('ocean')).toBeVisible()
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'share.localmm.appearance' }))
  const options = screen.getAllByRole('radio')
  expect(options).toHaveLength(6)
  await user.click(options[1]!)
  expect(screen.getByText('apricot')).toBeVisible()
  view.unmount()
  render(<Fixture />)
  expect(screen.getByText('apricot')).toBeVisible()
})

it('recovers from an unknown saved preference', () => {
  localStorage.setItem('localmm.chat.appearance.v1', 'removed-palette')
  document.documentElement.dataset.theme = 'light'
  render(<Fixture />)
  expect(screen.getByText('mint')).toBeVisible()
})
