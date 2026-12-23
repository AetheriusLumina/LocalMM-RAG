import type { PropsWithChildren } from 'react'
import { render, screen } from '@testing-library/react'
import StreamdownWrapper from '@/app/components/base/markdown/streamdown-wrapper'

vi.mock('@/app/components/base/chat/chat/context', () => ({ useChatContext: () => ({}) }))
// Keep the actual Link and URL validator: mocking Link hid the production bug.
vi.mock('@/app/components/base/markdown-blocks', async () => ({
  Link: (await import('@/app/components/base/markdown-blocks/link')).default,
  AudioBlock: ({ children }: PropsWithChildren) => <div>{children}</div>,
  Img: () => null,
  MarkdownButton: ({ children }: PropsWithChildren) => <button>{children}</button>,
  MarkdownForm: ({ children }: PropsWithChildren) => <form>{children}</form>,
  Paragraph: ({ children }: PropsWithChildren) => <p>{children}</p>,
  PluginImg: () => null,
  PluginParagraph: ({ children }: PropsWithChildren) => <p>{children}</p>,
  ThinkBlock: ({ children }: PropsWithChildren) => <details>{children}</details>,
  VideoBlock: ({ children }: PropsWithChildren) => <div>{children}</div>,
}))
vi.mock('@/app/components/base/markdown-blocks/code-block', () => ({ CodeBlock: () => null }))

const noteId = 'a'.repeat(32)
it.each(['static', 'streaming'] as const)(
  'keeps existing note download and review links usable through the real %s renderer',
  (mode) => {
    render(
      <StreamdownWrapper
        mode={mode}
        latexContent={`[学习笔记草稿](/localmm/api/learning-notes/${noteId}) · [查看 / 纠错](/localmm/notes/${noteId})`}
      />,
    )
    expect(screen.getByRole('link', { name: '学习笔记草稿' })).toHaveAttribute(
      'href',
      `/localmm/api/learning-notes/${noteId}`,
    )
    expect(screen.getByRole('link', { name: '查看 / 纠错' })).toHaveAttribute(
      'href',
      `/localmm/notes/${noteId}`,
    )
    expect(screen.getByRole('link', { name: '查看 / 纠错' })).toHaveAttribute(
      'rel',
      'noopener noreferrer',
    )
  },
)

it('retains rejection of other relative routes and unsafe schemes while preserving ordinary external links', () => {
  const invalid = [
    '/unrelated/path',
    '/localmm/notes/invalid',
    `/localmm/notes/${'A'.repeat(32)}`,
    `/localmm/notes/${noteId}/reviews`,
    `/localmm/notes/${noteId}?next=https://example.com`,
    '/localmm/notes/%2e%2e/other',
    'javascript:alert(1)',
  ]
  const content = invalid.map((href, index) => `[bad ${index}](${href})`).join('\n\n')
  render(
    <StreamdownWrapper
      mode="static"
      latexContent={`${content}\n\n[existing external](https://example.com/reference)`}
    />,
  )
  expect(screen.getAllByRole('link')).toHaveLength(1)
  expect(screen.getByRole('link', { name: 'existing external' })).toHaveAttribute(
    'href',
    'https://example.com/reference',
  )
})
