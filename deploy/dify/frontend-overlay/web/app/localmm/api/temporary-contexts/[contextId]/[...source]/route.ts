import { serviceHeaders } from '../../../library/operator'
import { temporaryDocumentId } from '@/app/components/localmm-chat/temporary-document-contract'
import { ProxyProblem } from '../../../library/proxy'
import { withTemporaryOwner } from '../../../temporary-documents/shared'
export const dynamic = 'force-dynamic'

export function GET(
  request: Request,
  context: { params: Promise<{ contextId: string; source: string[] }> },
) {
  return withTemporaryOwner(request, async (origin, owner) => {
    const params = await context.params
    const id = temporaryDocumentId.safeParse(params.contextId)
    const source = params.source.join('/')
    if (
      !id.success ||
      !/^(?:library\/sources\/[\w.-]{1,96}\/[\w.-]{1,96}\/source\.(?:pdf|original)|assets\/[0-9a-f]{64})$/.test(
        source,
      ) ||
      source.includes('..')
    )
      throw new ProxyProblem(400)
    const response = await fetch(`${origin}/temporary-contexts/${id.data}/${source}`, {
      headers: { 'X-LocalMM-Owner': owner, ...serviceHeaders() },
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(60_000)]),
    })
    if (!response.ok)
      throw new ProxyProblem([400, 404, 409].includes(response.status) ? response.status : 503)
    const media = response.headers.get('content-type')?.split(';')[0]
    if (
      !media ||
      ![
        'application/pdf',
        'application/octet-stream',
        'image/png',
        'image/jpeg',
        'image/webp',
      ].includes(media)
    )
      throw new ProxyProblem(503)
    return new Response(response.body, {
      headers: {
        'Content-Type': media,
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
        ...(media === 'application/octet-stream'
          ? { 'Content-Disposition': 'attachment; filename="source.original"' }
          : {}),
      },
    })
  })
}
