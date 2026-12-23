import { operatorCredentials, serviceHeaders } from './operator'
import type { ZodType } from 'zod'
import { resolveLocalBackendUrl } from '@/app/components/localmm-chat/backend-url'
import { getQueryClient } from '@/app/get-query-client'
import { serverUserProfileQueryOptions } from '@/features/account-profile/server'
import '@/service/console/server'

export class ProxyProblem extends Error {
  status: number
  constructor(status: number) {
    super('LocalMM request unavailable')
    this.status = status
  }
}
export const jsonResponse = (body: unknown, status = 200) =>
  Response.json(body, { status, headers: { 'Cache-Control': 'no-store' } })

function isSameOriginWrite(request: Request) {
  const origin = request.headers.get('origin')
  const configured = process.env.LOCALMM_PUBLIC_ORIGINS
  // Direct Next deployments can keep the original strict URL comparison.
  if (configured === undefined) return origin === new URL(request.url).origin
  try {
    const allowed = configured.split(',').map((value) => value.trim())
    if (
      !allowed.length ||
      !allowed.every((value) => {
        const url = new URL(value)
        return ['http:', 'https:'].includes(url.protocol) && url.origin === value
      })
    )
      return false
    if (!origin || !allowed.includes(origin)) return false
    // Next's request URL can contain its internal bind hostname. The trusted
    // ingress preserves Host; never let arbitrary X-Forwarded-* grant trust.
    return request.headers.get('host') === new URL(origin).host
  } catch {
    return false
  }
}

export async function withLocalMM(
  request: Request | undefined,
  operation: (origin: string, ownerId?: string) => Promise<Response>,
) {
  let ownerId: string | undefined
  try {
    const account = await getQueryClient().query(serverUserProfileQueryOptions())
    ownerId = account?.profile?.id
  } catch {
    return jsonResponse({ error: 'Dify sign-in required' }, 401)
  }
  try {
    const paired = operatorCredentials()
    if (paired && paired.owner !== ownerId) throw new ProxyProblem(403)
    // Mutations are same-origin only; a browser cannot use an authenticated session as a cross-site upload relay.
    if (request && request.method !== 'GET' && !isSameOriginWrite(request))
      throw new ProxyProblem(403)
    return await operation(resolveLocalBackendUrl(process.env.LOCALMM_BACKEND_URL), ownerId)
  } catch (error) {
    return jsonResponse(
      { error: 'LocalMM request unavailable' },
      error instanceof ProxyProblem ? error.status : 503,
    )
  }
}

export async function upstreamJSON<T>(
  origin: string,
  path: string,
  schema: ZodType<T>,
  init: RequestInit & { duplex?: 'half' } = {},
) {
  const response = await fetch(`${origin}${path}`, {
    ...init,
    ...(process.env.LOCALMM_ACCESS_FILE ? { headers: { ...init.headers, ...serviceHeaders() } } : {}),
    cache: 'no-store',
    redirect: 'error',
    signal: init.signal ?? AbortSignal.timeout(30_000),
  })
  if (!response.ok)
    throw new ProxyProblem(
      [400, 404, 409, 411, 413, 415, 422, 429, 503].includes(response.status)
        ? response.status
        : 503,
    )
  return schema.parse(await response.json())
}

export async function smallJSON<T>(request: Request, schema: ZodType<T>) {
  if (request.headers.get('content-type')?.split(';')[0] !== 'application/json' || !request.body)
    throw new ProxyProblem(400)
  const reader = request.body.getReader()
  const decoder = new TextDecoder()
  let text = ''
  let size = 0
  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > 8192) {
        await reader.cancel()
        throw new ProxyProblem(413)
      }
      text += decoder.decode(value, { stream: true })
    }
    text += decoder.decode()
    const result = schema.safeParse(JSON.parse(text))
    if (!result.success) throw new ProxyProblem(400)
    return result.data
  } catch (error) {
    if (error instanceof ProxyProblem) throw error
    throw new ProxyProblem(400)
  } finally {
    reader.releaseLock()
  }
}
