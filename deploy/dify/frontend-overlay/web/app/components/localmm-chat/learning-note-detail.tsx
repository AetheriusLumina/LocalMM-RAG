'use client'

import type { z } from 'zod'
import { queryOptions, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Markdown } from '@/app/components/base/markdown'
import Link from '@/next/link'
import { noteDetail, noteSources } from './learning-note-contract'

type Note = z.infer<typeof noteDetail>
class NoteProblem extends Error {
  status: number
  constructor(status: number) {
    super('Note unavailable')
    this.status = status
  }
}
async function loadJSON(url: string, init?: RequestInit) {
  const response = await fetch(url, { ...init, cache: 'no-store', redirect: 'error' })
  if (!response.ok) throw new NoteProblem(response.status)
  return response.json()
}

export function LearningNoteDetail({ noteId }: { noteId: string }) {
  const client = useQueryClient()
  const base = `/localmm/api/learning-notes/${noteId}`
  const key = ['localmm-note-detail', base]
  const [readSources, setReadSources] = useState(false)
  const [comment, setComment] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  // Keep the request ID across transport retries; a timeout may follow a commit.
  const pendingRef = useRef<{ fingerprint: string; id: string } | null>(null)
  const note = useQuery(
    queryOptions({
      queryKey: key,
      queryFn: async () => noteDetail.parse(await loadJSON(`${base}/details`)),
      retry: false,
      gcTime: 0,
      refetchOnWindowFocus: false,
    }),
  )
  const sources = useQuery(
    queryOptions({
      queryKey: ['localmm-note-sources', base],
      queryFn: async () => noteSources.parse(await loadJSON(`${base}/sources`)),
      enabled: readSources && !!note.data && !note.isError,
      retry: false,
      gcTime: 0,
      refetchOnWindowFocus: false,
    }),
  )
  async function save(action: 'flag' | 'withdraw' | 'restore') {
    if (!note.data || saving || !comment.trim()) return
    const input = { action, comment: comment.trim(), expected_revision: note.data.review.revision }
    const fingerprint = JSON.stringify(input)
    if (pendingRef.current?.fingerprint !== fingerprint)
      pendingRef.current = { fingerprint, id: crypto.randomUUID().replaceAll('-', '') }
    setSaving(true)
    setError('')
    try {
      const updated: Note = noteDetail.parse(
        await loadJSON(`${base}/details`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...input, request_id: pendingRef.current.id }),
        }),
      )
      client.setQueryData(key, updated)
      pendingRef.current = null
      setComment('')
    } catch (problem) {
      setError(
        problem instanceof NoteProblem && problem.status === 409
          ? '记录已变化，请刷新后重试；你的说明仍保留。'
          : '保存失败，你的说明仍保留，可重试。',
      )
    } finally {
      setSaving(false)
    }
  }
  const data = note.data
  const studyExcerpt = data?.review.status === 'active' ? data.study_excerpt : undefined
  const status =
    data?.review.status === 'flagged'
      ? '已标记待纠错，暂停推荐'
      : data?.review.status === 'withdrawn'
        ? '已撤回推荐'
        : data?.state === 'pending'
          ? '待补全的草稿'
          : '未核验草稿'
  const button = 'rounded-lg border border-divider-regular px-3 py-2 text-sm disabled:opacity-50'
  return (
    <main className="min-h-screen bg-background-body p-4 text-text-primary md:p-8">
      <div className="mx-auto flex max-w-4xl flex-col gap-5">
        <nav className="flex flex-wrap items-center justify-between gap-3">
          <Link href="/localmm/chat">返回聊天</Link>
          <a href={base}>下载 Markdown</a>
        </nav>
        {note.isPending && <p role="status">正在读取学习记录…</p>}
        {note.isError && (
          <p role="alert">
            {note.error instanceof NoteProblem && note.error.status === 401
              ? '请先登录 Dify，再查看自己的学习记录。'
              : '记录暂不可用，可能无权访问或来源已变化。'}
          </p>
        )}
        {data && !note.isError && (
          <>
            <header>
              <h1 className="text-xl font-semibold">{data.question}</h1>
              <p className="mt-2 text-sm text-text-secondary">
                {status}。原稿和用户说明都不是教材证据，仍需核对原文。
              </p>
            </header>
            <section aria-label="笔记草稿" className="rounded-xl border border-divider-regular p-4">
              {studyExcerpt ? (
                <>
                  <h2 className="font-semibold">复习提要</h2>
                  <p className="mb-3 text-sm text-text-secondary">摘自完整回答，仍需核对原文。</p>
                  <Markdown content={studyExcerpt} />
                  <details className="mt-4">
                    <summary className="cursor-pointer">展开完整草稿</summary>
                    <Markdown content={data.markdown} />
                  </details>
                </>
              ) : (
                <Markdown content={data.markdown} />
              )}
            </section>
            <section
              aria-label="纠错与撤回"
              className="flex flex-col gap-3 rounded-xl border border-divider-regular p-4"
            >
              <h2 className="font-semibold">纠错与撤回</h2>
              <p className="text-sm text-text-secondary">
                保留原稿，暂停推荐自己相同问法的记录。说明待核验，不自动写入模型知识；不同问法仍需分别检查。确认原稿可用后，填写说明可恢复同一问法的推荐。
              </p>
              <label htmlFor="note-review-comment">纠错或撤回说明</label>
              <textarea
                id="note-review-comment"
                value={comment}
                disabled={saving}
                onChange={(event) => setComment(event.target.value)}
                maxLength={2000}
                rows={3}
                className="rounded-lg border border-divider-regular bg-components-input-bg-normal p-3"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className={button}
                  disabled={saving || !comment.trim() || data.review.revision >= 64}
                  onClick={() => void save('flag')}
                >
                  标记有误
                </button>
                <button
                  type="button"
                  className={button}
                  disabled={saving || !comment.trim() || data.review.revision >= 64}
                  onClick={() => void save('withdraw')}
                >
                  撤回推荐
                </button>
                {data.review.status !== 'active' && (
                  <button
                    type="button"
                    className={button}
                    disabled={saving || !comment.trim() || data.review.revision >= 64}
                    onClick={() => void save('restore')}
                  >
                    恢复推荐
                  </button>
                )}
                <button
                  type="button"
                  className={button}
                  disabled={saving}
                  onClick={() => void note.refetch()}
                >
                  刷新记录
                </button>
              </div>
              {saving && <p role="status">正在保存…</p>}
              {error && <p role="alert">{error}</p>}
              {data.review.events.length > 0 && (
                <details>
                  <summary>纠错历史（未经独立核验）</summary>
                  <ol>
                    {data.review.events.map((event) => (
                      <li key={event.revision} className="mt-2 whitespace-pre-wrap">
                        {event.revision}. {event.action === 'flag' ? '标记有误' : event.action === 'restore' ? '恢复推荐' : '撤回推荐'}：
                        {event.comment}
                      </li>
                    ))}
                  </ol>
                </details>
              )}
            </section>
            <section
              aria-label="教材原文"
              className="flex flex-col gap-3 rounded-xl border border-divider-regular p-4"
            >
              <button
                type="button"
                className={button}
                disabled={sources.isFetching}
                onClick={() => {
                  if (readSources) void sources.refetch()
                  else setReadSources(true)
                }}
              >
                核对原文
              </button>
              {readSources && sources.isFetching && <p role="status">正在核对来源版本与文本…</p>}
              {readSources && sources.isError && (
                <p role="alert">原文未能读取，可能书籍版本已变化。请重试或查看原页。</p>
              )}
              {sources.data &&
                !sources.isError &&
                !sources.isFetching &&
                sources.data.sources.map((source) => (
                  <article key={source.chunk_id}>
                    <h2 className="font-semibold">
                      {source.book_title} ·{' '}
                      {source.locator_kind === 'rendered_pdf_candidates'
                        ? '生成PDF候选页（待核验）'
                        : source.locator_kind === 'rendered_pdf_page'
                          ? '生成浏览页'
                          : 'PDF页序'}{' '}
                      {source.locator_kind === 'rendered_pdf_candidates' &&
                      source.candidate_pdf_pages
                        ? source.candidate_pdf_pages.join('、')
                        : source.pdf_pages.join('–')}
                    </h2>
                    <pre className="mt-2 max-h-64 overflow-auto text-sm whitespace-pre-wrap">
                      {source.text}
                    </pre>
                  </article>
                ))}
            </section>
          </>
        )}
      </div>
    </main>
  )
}
