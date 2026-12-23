import { z } from 'zod'
import { getLocaleOnServer, getTranslation } from '@/i18n-config/server'
import { notFound, redirect } from '@/next/navigation'
import {
  getServerConsoleRequestHeaders,
  resolveServerConsoleApiUrl,
} from '@/service/console/server'

export const dynamic = 'force-dynamic'

const uuid = z.uuid()
const routeParams = z.object({ conversation: uuid.optional(), cursor: uuid.optional() }).strict()
const record = z.object({ id: uuid, created_at: z.iso.datetime() })
const conversation = record.extend({ name: z.string() })
const message = record.extend({ query: z.string(), answer: z.string() })
const nextCursor = uuid.nullable()
const conversations = z.object({ records: z.array(conversation), next_cursor: nextCursor })
const messages = z.object({ records: z.array(message), next_cursor: nextCursor })

function historyUrl(conversationId?: string, cursor?: string) {
  const params = new URLSearchParams()
  if (conversationId) params.set('conversation', conversationId)
  if (cursor) params.set('cursor', cursor)
  return params.size ? `/localmm/history?${params}` : '/localmm/history'
}

async function fetchHistory(url: URL) {
  return fetch(url, {
    headers: await getServerConsoleRequestHeaders(),
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(15000),
  })
}

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>
}) {
  const params = routeParams.safeParse(await searchParams)
  const appId = uuid.safeParse(process.env.LOCALMM_APP_ID)
  if (process.env.LOCALMM_HISTORY_ENABLED !== 'true' || !appId.success || !params.success)
    notFound()
  const { conversation: selected, cursor } = params.data
  const suffix = selected ? `/${selected}/messages` : ''
  const endpoint = resolveServerConsoleApiUrl(`/localmm/apps/${appId.data}/conversations${suffix}`)
  if (!endpoint) throw new Error('Server console API URL is not configured')
  const url = new URL(endpoint)
  if (cursor) url.searchParams.set('cursor', cursor)
  const response = await fetchHistory(url)
  if (response.status === 401)
    redirect(`/signin?redirect_url=${encodeURIComponent(historyUrl(selected, cursor))}`)
  if (response.status === 403 || response.status === 404) notFound()
  if (!response.ok) throw new Error('Conversation history unavailable')

  const page = (selected ? messages : conversations).parse(await response.json())
  const locale = await getLocaleOnServer()
  const { t } = await getTranslation(locale, 'share')
  const { t: common } = await getTranslation(locale, 'common')
  const date = new Intl.DateTimeFormat(locale, {
    dateStyle: 'medium',
    timeStyle: 'long',
    timeZone: 'UTC',
  })
  const linkClass =
    'text-text-accent underline focus-visible:ring-2 focus-visible:ring-state-accent-solid'
  return (
    <main className="mx-auto max-w-3xl space-y-5 p-6">
      <h1 className="system-xl-semibold text-text-primary">
        {t(($) => $['localmm.previousChats'], { ns: 'share' })}
      </h1>
      {(selected || cursor) && (
        <a href={historyUrl()} className={linkClass}>
          {common(($) => $['operation.back'], { ns: 'common' })}
        </a>
      )}
      {!page.records.length && <p>{common(($) => $.noData, { ns: 'common' })}</p>}
      <ol className="space-y-4">
        {page.records.map((item) => (
          <li key={item.id} className="space-y-2 rounded-lg border border-divider-subtle p-4">
            <time dateTime={item.created_at} className="system-xs-regular text-text-tertiary">
              {date.format(new Date(item.created_at))}
            </time>
            {'name' in item ? (
              <p>
                <a href={historyUrl(item.id)} className={linkClass}>
                  {item.name || t(($) => $['chat.newChatDefaultName'], { ns: 'share' })}
                </a>
              </p>
            ) : (
              <>
                <h2 className="system-md-semibold wrap-anywhere whitespace-pre-wrap">
                  {item.query}
                </h2>
                <p className="wrap-anywhere whitespace-pre-wrap">{item.answer}</p>
              </>
            )}
          </li>
        ))}
      </ol>
      {page.next_cursor && (
        <a href={historyUrl(selected, page.next_cursor)} className={linkClass}>
          {common(($) => $['pagination.next'], { ns: 'common' })}
        </a>
      )}
    </main>
  )
}
