import type { TemporaryDocumentsQueue } from './use-temporary-documents'
import { Button } from '@langgenius/dify-ui/button'
import { useRef } from 'react'
import { documentActive } from './temporary-document-contract'

export function TemporaryDocumentComposer({
  documents,
  disabled,
  pickerRef,
}: {
  documents: TemporaryDocumentsQueue
  disabled: boolean
  pickerRef?: React.RefObject<HTMLInputElement | null>
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  // Older backends remain usable while this optional capability is unavailable.
  if (!documents.limits.isSuccess) return null
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <input
        ref={pickerRef ?? inputRef}
        type="file"
        multiple
        className="sr-only"
        aria-label="本场临时文档"
        accept={documents.limits.data.supported_extensions
          .map((extension) => `.${extension}`)
          .join(',')}
        disabled={disabled || documents.busy}
        onChange={(event) => {
          const files = Array.from(event.currentTarget.files ?? [])
          event.currentTarget.value = ''
          documents.add(files)
        }}
      />
      {!pickerRef && (
        <Button
          size="small"
          variant="ghost"
          aria-label="附加本场文档"
          title="本次文档与已选教材联合回答，原件保留在本地，不自动加入长期知识库。"
          disabled={disabled || documents.busy || documents.items.length >= 3}
          onClick={() => inputRef.current?.click()}
        >
          📎
        </Button>
      )}
      {documents.items.map((item) => (
        <span
          key={item.id}
          className="inline-flex max-w-56 items-center gap-1 rounded-lg bg-background-section px-2 system-xs-regular"
        >
          <span className="truncate" title={item.filename}>
            {item.filename}
          </span>
          {documents.statusUnavailable.has(item.id) ? (
            <span role="status" className="text-text-accent">
              状态暂不可用
            </span>
          ) : (
            documentActive(item) && (
              <span role="status" className="text-text-accent">
                解析中
              </span>
            )
          )}
          {['failed', 'interrupted'].includes(item.stage) && (
            <span role="alert" title={item.error_message}>
              解析失败，原件保留
            </span>
          )}
          <button
            type="button"
            aria-label={`移除本场文档 ${item.filename}`}
            disabled={disabled || documents.busy}
            onClick={() => documents.remove(item.id)}
          >
            ×
          </button>
        </span>
      ))}
      {documents.statusError && (
        <Button size="small" variant="ghost" disabled={disabled} onClick={documents.refresh}>
          重读文档状态
        </Button>
      )}
      {documents.error && (
        <>
          <span role="alert" className="system-xs-regular text-text-accent">
            {documents.error}
          </span>
          <Button
            size="small"
            variant="ghost"
            disabled={disabled || documents.busy}
            onClick={documents.acknowledgeUploadError}
          >
            {documents.items.length ? '仅使用已上传文档' : '取消本次上传'}
          </Button>
        </>
      )}
    </div>
  )
}
