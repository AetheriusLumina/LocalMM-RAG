'use client'

import type { AttachmentQueue } from './use-attachments'
import { Button } from '@langgenius/dify-ui/button'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { basePath } from '@/utils/var'

export function AttachmentComposer({
  queue,
  disabled,
  pickerRef,
}: {
  queue: AttachmentQueue
  disabled: boolean
  pickerRef?: React.RefObject<HTMLInputElement | null>
}) {
  const { t } = useTranslation()
  const inputRef = useRef<HTMLInputElement>(null)
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <input
        ref={pickerRef ?? inputRef}
        type="file"
        className="sr-only"
        multiple
        accept="image/png,image/jpeg,image/webp"
        aria-label={t(($) => $['localmm.attachImages'], { ns: 'share' })}
        disabled={disabled || queue.busy}
        onChange={(event) => {
          const files = Array.from(event.currentTarget.files ?? [])
          event.currentTarget.value = ''
          void queue.add(files)
        }}
      />
      {!pickerRef && (
        <Button
          size="small"
          variant="ghost"
          disabled={disabled || queue.busy}
          aria-label={t(($) => $['localmm.addImages'], { ns: 'share' })}
          title={t(($) => $['localmm.imageNote'], { ns: 'share' })}
          onClick={() => inputRef.current?.click()}
        >
          <span aria-hidden="true">🖼</span>
        </Button>
      )}
      {queue.busy && (
        <span role="status" className="system-xs-regular text-text-accent">
          {t(($) => $['localmm.imageUploading'], { ns: 'share' })}
        </span>
      )}
      {queue.items.length > 0 && (
        <div role="status" className="flex min-w-0 flex-wrap gap-1">
          {queue.items.map((item) => (
            <span
              key={item.id}
              className="inline-flex max-w-48 items-center gap-1 rounded-lg bg-background-section px-2 system-xs-regular"
            >
              <a
                className="truncate text-text-accent underline"
                title={item.filename}
                aria-label={`预览图片 ${item.filename}`}
                href={`${basePath}/localmm/api/chat-attachments/${encodeURIComponent(item.id)}`}
                target="_blank"
                rel="noopener noreferrer"
              >
                {item.filename}
              </a>
              <button
                type="button"
                disabled={disabled || queue.busy}
                aria-label={t(($) => $['localmm.removeImage'], {
                  ns: 'share',
                  filename: item.filename,
                })}
                onClick={() => queue.remove(item.id)}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      {!queue.items.length && !!queue.lastSent.length && (
        <Button
          size="small"
          variant="ghost"
          disabled={disabled || queue.busy}
          aria-label={t(($) => $['localmm.restoreImages'], { ns: 'share' })}
          title={t(($) => $['localmm.restoreImages'], { ns: 'share' })}
          onClick={queue.restoreLast}
        >
          ↶
        </Button>
      )}
      {queue.error && (
        <span role="alert" className="system-xs-regular text-text-destructive">
          {t(
            ($) =>
              $[queue.error === 'imageLimit' ? 'localmm.imageLimit' : 'localmm.imageUploadError'],
            { ns: 'share' },
          )}
        </span>
      )}
    </div>
  )
}
