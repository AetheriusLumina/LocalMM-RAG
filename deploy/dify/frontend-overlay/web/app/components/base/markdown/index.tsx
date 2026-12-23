import type { SimplePluginInfo, StreamdownWrapperProps } from './streamdown-wrapper'
import { cn } from '@langgenius/dify-ui/cn'
import { flow } from 'es-toolkit/compat'
import { memo, useMemo, useSyncExternalStore } from 'react'
import StreamdownWrapper from './streamdown-wrapper'
import { preprocessLaTeX, preprocessThinkTag } from './markdown-utils'

// Keep server output empty, but do not require a second network request
// before a mounted answer can display its text.
const subscribe = () => () => {}
const client = () => true
const server = () => false

const preprocess = flow([preprocessThinkTag, preprocessLaTeX])

const EMPTY_COMPONENTS = {} as const

/**
 * @fileoverview Main Markdown rendering component.
 * This file was refactored to extract individual block renderers and utility functions
 * into separate modules for better organization and maintainability as of [Date of refactor].
 * Further refactoring candidates (custom block components not fitting general categories)
 * are noted in their respective files if applicable.
 */
export type MarkdownProps = {
  content: string
  className?: string
  pluginInfo?: SimplePluginInfo
} & Pick<
  StreamdownWrapperProps,
  | 'customComponents'
  | 'customDisallowedElements'
  | 'remarkPlugins'
  | 'rehypePlugins'
  | 'isAnimating'
  | 'mode'
>

export const Markdown = memo((props: MarkdownProps) => {
  const {
    content,
    customComponents = EMPTY_COMPONENTS,
    pluginInfo,
    isAnimating,
    customDisallowedElements,
    remarkPlugins,
    rehypePlugins,
    mode,
    className,
  } = props
  const mounted = useSyncExternalStore(subscribe, client, server)
  const latexContent = useMemo(() => preprocess(content), [content])

  return (
    <div
      className={cn('markdown-body', 'text-text-primary!', className)}
      data-testid="markdown-body"
    >
      {mounted && <StreamdownWrapper
        pluginInfo={pluginInfo}
        latexContent={latexContent}
        customComponents={customComponents}
        customDisallowedElements={customDisallowedElements}
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins}
        isAnimating={isAnimating}
        mode={mode}
      />}
    </div>
  )
})

Markdown.displayName = 'Markdown'
