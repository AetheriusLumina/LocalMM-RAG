import {
  attachmentResponseSchema,
  IMAGE_UPLOAD_CAP,
  imageFilenameSchema,
  imageMediaSchema,
} from '@/app/components/localmm-chat/attachment-contract'
import { jsonResponse, ProxyProblem, upstreamJSON, withLocalMM } from '../library/proxy'
export const dynamic = 'force-dynamic'

export async function POST(request: Request) {
  return withLocalMM(request, async (origin) => {
    const filename = imageFilenameSchema.safeParse(
      new URL(request.url).searchParams.get('filename'),
    )
    const media = imageMediaSchema.safeParse(request.headers.get('content-type')?.split(';')[0])
    if (!filename.success || !media.success) throw new ProxyProblem(400)
    const declared = request.headers.get('content-length')
    if (!declared) throw new ProxyProblem(411)
    if (!/^\d+$/.test(declared)) throw new ProxyProblem(400)
    const length = Number(declared)
    if (!Number.isSafeInteger(length) || length > IMAGE_UPLOAD_CAP) throw new ProxyProblem(413)
    if (length < 1 || !request.body) throw new ProxyProblem(400)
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
    const bytes = new Uint8Array(size)
    let offset = 0
    for (const chunk of chunks) {
      bytes.set(chunk, offset)
      offset += chunk.byteLength
    }
    // Only verified opaque IDs return to the browser; disk paths are stripped.
    const body = await upstreamJSON(
      origin,
      `/chat-attachments?filename=${encodeURIComponent(filename.data)}`,
      attachmentResponseSchema,
      {
        method: 'POST',
        headers: { 'Content-Type': media.data, 'Content-Length': String(length) },
        body: bytes,
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(60_000)]),
      },
    )
    return jsonResponse(body, 201)
  })
}
