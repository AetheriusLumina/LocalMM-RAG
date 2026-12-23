import { ProxyProblem, withLocalMM } from '../../library/proxy'
import { serviceHeaders } from '../../library/operator'
export const dynamic = 'force-dynamic'

const supported = new Set(['application/pdf', 'image/png', 'image/jpeg', 'image/webp',
  'text/csv', 'text/markdown', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'])
export function GET(request: Request, context: { params: Promise<{ path: string[] }> }) {
  return withLocalMM(request, async origin => {
    const parts = (await context.params).path
    const source = parts.join('/')
    if (!parts.every(p => /^[a-zA-Z0-9_.-]{1,96}$/.test(p) && p !== '.' && !p.includes('..'))
        || !/^(?:library\/sources\/[\w.-]+\/[\w.-]+\/source\.(?:pdf|original)|assets\/[0-9a-f]{64})$/.test(source))
      throw new ProxyProblem(400)
    const r = await fetch(origin + '/' + source, {
      cache: 'no-store', redirect: 'error', headers: serviceHeaders(),
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(90_000)]),
    })
    if (!r.ok) throw new ProxyProblem([400, 403, 404, 409].includes(r.status) ? r.status : 503)
    const media = r.headers.get('content-type')?.split(';')[0]
    if (!media || !supported.has(media)) throw new ProxyProblem(503)
    const disposition = r.headers.get('content-disposition') || ''
    const name = disposition.match(/filename="source\.(pdf|md|csv|docx)"/)?.[1]
    return new Response(r.body, { headers: {
      'Content-Type': media, 'Cache-Control': 'private, no-store',
      'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
      'Cross-Origin-Resource-Policy': 'same-origin',
      ...(name && name !== 'pdf' ? { 'Content-Disposition': 'attachment; filename="source.' + name + '"' } : {}),
    } })
  })
}
