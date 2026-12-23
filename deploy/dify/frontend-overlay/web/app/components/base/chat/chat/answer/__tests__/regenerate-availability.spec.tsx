import type { ChatContextValue } from '../../context'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChatContext } from '../../context'
import Operation from '../operation'

const item = { id: 'answer', content: 'A saved answer.', isAnswer: true }

function renderActions(context: Partial<ChatContextValue> = {}) {
  return render(
    <ChatContext.Provider value={{ chatList: [], ...context }}>
      <Operation
        item={item}
        question="What does the note say?"
        index={0}
        maxSize={500}
        contentWidth={200}
        hasWorkflowProcess={false}
      />
    </ChatContext.Provider>,
  )
}

it('keeps copy available when the caller has no regeneration action', () => {
  renderActions({ showRegenerate: true })
  expect(screen.getByRole('button', { name: /operation.copy/i })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /operation.regenerate/i })).not.toBeInTheDocument()
})

it('passes the current answer to a configured regeneration action', async () => {
  const onRegenerate = vi.fn()
  renderActions({ onRegenerate })
  await userEvent.click(screen.getByRole('button', { name: /operation.regenerate/i }))
  expect(onRegenerate).toHaveBeenCalledWith(item)
})
