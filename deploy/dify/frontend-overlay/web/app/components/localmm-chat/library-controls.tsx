'use client'

import type { RefObject } from 'react'
import type { LibraryState } from './use-library'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Input } from '@langgenius/dify-ui/input'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { bookKey, formatMiB, PROJECT_UPLOAD_CAP } from './library-contract'

export function LibraryControls({
  library,
  responding,
  fileInputRef,
  uploadOpen,
  onUploadOpenChange,
}: {
  library: LibraryState
  responding: boolean
  fileInputRef?: RefObject<HTMLInputElement | null>
  uploadOpen: boolean
  onUploadOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation()
  const [file, setFile] = useState<File>()
  const [removing, setRemoving] = useState('')
  const [title, setTitle] = useState('')
  const titleValid = title.trim().length > 0 && title.length <= 200
  const fileId = useId()
  const titleId = useId()
  const policy = library.query.data?.limits
  const cap = Math.min(PROJECT_UPLOAD_CAP, policy?.max_upload_bytes ?? PROJECT_UPLOAD_CAP)
  const supported =
    !!file &&
    !!policy &&
    file.size > 0 &&
    file.size <= cap &&
    policy.supported_extensions.includes(file.name.split('.').at(-1)?.toLowerCase() ?? '')
  const enabled = library.books.filter((book) => book.default_search_enabled)
  const excluded = library.books.filter((book) => !book.default_search_enabled)
  const bookRow = (book: (typeof library.books)[number]) => (
    <div key={bookKey(book)}>
    <div className="flex items-center gap-1">
    <label
      className="flex min-w-0 grow cursor-pointer items-start gap-2 rounded-lg px-2 py-2 hover:bg-state-base-hover"
    >
      <Checkbox
        checked={library.isSelected(book)}
        disabled={responding || !library.query.isSuccess}
        onCheckedChange={(checked) => library.toggle(book, checked)}
      />
      <span className="min-w-0 system-sm-regular wrap-anywhere">{book.title}</span>
    </label>
    {library.remove && <Button size="small" variant="ghost" aria-label={`删除资料 ${book.title} ${book.version}`}
      disabled={library.remove.isPending} onClick={() => setRemoving(bookKey(book))}>
      <i aria-hidden="true" className="i-ri-delete-bin-line size-4" />
    </Button>}
    </div>
    {removing === bookKey(book) && <div role="group" aria-label="确认移除资料" className="rounded-lg border p-2">
      <p>永久删除《{book.title}》的这个版本（{book.version}）、原件和索引？旧链接将失效，聊天记录和笔记仍保留。</p>
      <Button size="small" disabled={library.remove.isPending} onClick={() => setRemoving('')}>取消</Button>
      <Button size="small" disabled={library.remove.isPending} onClick={() => library.remove.mutate(book, {
        onSuccess: () => setRemoving(''),
      })}>确认永久删除</Button>
    </div>}
    </div>
  )
  return (
    <div className="space-y-3 system-xs-regular text-text-secondary">
      <div className="flex flex-wrap items-center gap-1">
        <Button
          size="small"
          variant="ghost"
          onClick={() => onUploadOpenChange(!uploadOpen)}
          aria-expanded={uploadOpen}
        >
          {t(($) => $['localmm.addDocuments'], { ns: 'share' })}
        </Button>
        <Button
          size="small"
          variant="ghost"
          loading={library.query.isFetching}
          onClick={() => {
            void library.query.refetch()
          }}
        >
          {t(($) => $['localmm.refreshData'], { ns: 'share' })}
        </Button>
      </div>
      {library.remove?.isError && <p role="alert">未能确认删除，请刷新并检查任务状态。</p>}
      {library.remove?.data && <p role="status">已移出知识库，有文件仍被占用。关闭相关文件并重启本机服务后会重试清理。</p>}
      {library.query.isError && (
        <p role="alert">{t(($) => $['localmm.libraryUnavailable'], { ns: 'share' })}</p>
      )}
      {/* Keep the file input mounted so the composer's + can open it synchronously. */}
      <form
        hidden={!uploadOpen}
        className="space-y-2 rounded-xl bg-background-section p-3"
        onSubmit={(event) => {
          event.preventDefault()
          if (file && supported && titleValid) library.upload.mutate({ file, title: title.trim() })
        }}
      >
        <label htmlFor={fileId} className="block">
          {t(($) => $['localmm.documentFile'], { ns: 'share' })}
        </label>
        <input
          id={fileId}
          ref={fileInputRef}
          type="file"
          className="w-full min-w-0"
          accept={policy?.supported_extensions.map((extension) => `.${extension}`).join(',')}
          disabled={!library.query.isSuccess || library.upload.isPending}
          onChange={(event) => {
            const selected = event.target.files?.[0]
            setFile(selected)
            // The task API accepts at most 200 characters. Preserve full code points.
            if (selected) setTitle(selected.name.slice(0, 200).replace(/[\uD800-\uDBFF]$/, ''))
          }}
        />
        <label htmlFor={titleId} className="block">
          {t(($) => $['localmm.documentTitle'], { ns: 'share' })}
        </label>
        <Input
          id={titleId}
          value={title}
          maxLength={200}
          onChange={(event) => setTitle(event.target.value)}
          disabled={library.upload.isPending}
        />
        <p className="text-text-quaternary">
          {formatMiB(cap)} ·{' '}
          {policy?.supported_extensions.map((extension) => `.${extension}`).join(', ')}
        </p>
        {file && !supported && (
          <p role="alert">{t(($) => $['localmm.unsupportedFile'], { ns: 'share' })}</p>
        )}
        <Button
          size="small"
          type="submit"
          loading={library.upload.isPending}
          disabled={!supported || !titleValid || !library.query.isSuccess}
        >
          {t(($) => $['localmm.importDocument'], { ns: 'share' })}
        </Button>
        {library.upload.isError && (
          <p role="alert">{t(($) => $['localmm.importFailed'], { ns: 'share' })}</p>
        )}
      </form>
      <fieldset disabled={responding} className="space-y-1">
        <legend className="sr-only">{t(($) => $['localmm.libraryScope'], { ns: 'share' })}</legend>
        <Button
          size="small"
          variant="ghost"
          disabled={responding}
          onClick={() => library.setSelection([])}
          aria-pressed={library.defaultScope}
        >
          {t(($) => $['localmm.legacyBook'], { ns: 'share' })}
        </Button>
        {!library.selectionValid && (
          <p role="alert">{t(($) => $['localmm.selectionUnavailable'], { ns: 'share' })}</p>
        )}
        {!enabled.length && <p>{t(($) => $['localmm.noReadyBooks'], { ns: 'share' })}</p>}
        {enabled.map(bookRow)}
        {excluded.length > 0 && (
          <details className="pt-2">
            <summary className="cursor-pointer text-text-quaternary focus-visible:ring-2 focus-visible:ring-state-accent-solid">
              {t(($) => $['localmm.otherDocuments'], { ns: 'share' })} ({excluded.length})
            </summary>
            {excluded.map(bookRow)}
          </details>
        )}
      </fieldset>
    </div>
  )
}
