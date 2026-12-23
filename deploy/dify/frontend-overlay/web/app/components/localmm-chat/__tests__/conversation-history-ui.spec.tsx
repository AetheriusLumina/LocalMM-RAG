import { fireEvent, render, screen } from '@testing-library/react'
import { ConversationHistory } from '../conversation-history'

const items = [
  { id: 'q0', isAnswer: false, content: '北半球500 hPa' },
  { id: 'a0', isAnswer: true, content: '旧说法不一定正确[E1]。' },
  { id: 'q1', isAnswer: false, content: '失败问题' },
  { id: 'a1', isAnswer: true, content: '错误', isError: true },
]

it('only reveals verbatim local text on request, without network or automatic selection', () => {
  const fetcher = vi.fn()
  vi.stubGlobal('fetch', fetcher)
  const select = vi.fn()
  render(<ConversationHistory items={items} onSelect={select} />)
  fireEvent.click(screen.getByText('share.localmm.historyTitle'))
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '500' } })
  expect(screen.queryByText('旧说法不一定正确[E1]。')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /share.localmm.historyView/ }))
  expect(screen.getByText('旧说法不一定正确[E1]。')).toBeInTheDocument()
  expect(select).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'share.localmm.historyUse' }))
  expect(select).toHaveBeenLastCalledWith('a0')
  expect(fetcher).not.toHaveBeenCalled()
  vi.unstubAllGlobals()
})

it('blocks failed answers and selection while busy, and allows clearing a reference', () => {
  const select = vi.fn()
  const view = render(
    <ConversationHistory items={items} onSelect={select} selectedAnswerId="a0" disabled />,
  )
  fireEvent.click(screen.getByText('share.localmm.historyTitle'))
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '失败问题' } })
  fireEvent.click(screen.getByRole('button', { name: /share.localmm.historyView/ }))
  expect(screen.getByRole('button', { name: 'share.localmm.historyUse' })).toBeDisabled()
  view.rerender(<ConversationHistory items={items} onSelect={select} selectedAnswerId="a0" />)
  fireEvent.click(screen.getByRole('button', { name: 'share.localmm.historyClear' }))
  expect(select).toHaveBeenLastCalledWith(undefined)
})

it('paginates many matches and resets the visible batch when query changes', () => {
  const many = Array.from({ length: 26 }, (_, index) => [
    { id: `q${index}`, isAnswer: false, content: `共同问题${index}` },
    { id: `a${index}`, isAnswer: true, content: `回答${index}` },
  ]).flat()
  render(<ConversationHistory items={many} onSelect={vi.fn()} />)
  fireEvent.click(screen.getByText('share.localmm.historyTitle'))
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '共同' } })
  expect(screen.getAllByRole('button', { name: /share.localmm.historyView/ })).toHaveLength(20)
  fireEvent.click(screen.getByRole('button', { name: 'share.localmm.historyMore' }))
  expect(screen.getAllByRole('button', { name: /share.localmm.historyView/ })).toHaveLength(26)
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '共同问题2' } })
  expect(screen.getAllByRole('button', { name: /share.localmm.historyView/ })).toHaveLength(7)
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: '[.*]' } })
  expect(screen.getByRole('status')).toHaveTextContent('share.localmm.historyNone')
})
