import { filenameSchema, PROJECT_UPLOAD_CAP } from '@/app/components/localmm-chat/library-contract'
import {
  temporaryDocumentLimits,
  temporaryDocumentResponse,
} from '@/app/components/localmm-chat/temporary-document-contract'
import { jsonResponse, ProxyProblem, upstreamJSON } from '../library/proxy'
import { withTemporaryOwner } from './shared'
export const dynamic = 'force-dynamic'

export function GET(request: Request) {
  return withTemporaryOwner(request, async (origin, owner) =>
    jsonResponse(
      await upstreamJSON(origin, '/temporary-documents', temporaryDocumentLimits, {
        headers: { 'X-LocalMM-Owner': owner },
      }),
    ),
  )
}

export function POST(request: Request) {
  return withTemporaryOwner(request, async (origin, owner) => {
    const filename = filenameSchema.safeParse(new URL(request.url).searchParams.get('filename'))
    const declared = request.headers.get('content-length')
    if (
      !filename.success ||
      !/\.(?:pdf|docx|md)$/i.test(filename.data) ||
      request.headers.get('content-type')?.split(';')[0] !== 'application/octet-stream'
    )
      throw new ProxyProblem(400)
    if (!declared) throw new ProxyProblem(411)
    if (!/^\d+$/.test(declared)) throw new ProxyProblem(400)
    const length = Number(declared)
    if (!Number.isSafeInteger(length) || length > PROJECT_UPLOAD_CAP) throw new ProxyProblem(413)
    if (!length || !request.body) throw new ProxyProblem(400)
    const reader = request.body.getReader()
    const chunks: Uint8Array[] = []
    let size = 0
    try {
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        size += value.byteLength
        if (size > length) {
          await reader.cancel()
          throw new ProxyProblem(400)
        }
        chunks.push(value)
      }
    } finally {
      reader.releaseLock()
    }
    if (size !== length) throw new ProxyProblem(400)
    const content = new Uint8Array(size)
    let offset = 0
    for (const chunk of chunks) {
      content.set(chunk, offset)
      offset += chunk.byteLength
    }
    const result = await upstreamJSON(
      origin,
      `/temporary-documents?filename=${encodeURIComponent(filename.data)}`,
      temporaryDocumentResponse,
      {
        method: 'POST',
        headers: {
          'X-LocalMM-Owner': owner,
          'Content-Type': 'application/octet-stream',
          'Content-Length': String(length),
        },
        body: content,
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(60_000)]),
      },
    )
    return jsonResponse(result, 201)
  })
}
