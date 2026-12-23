import {
  filenameSchema,
  librarySchema,
  PROJECT_UPLOAD_CAP,
  uploadResponseSchema,
} from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, ProxyProblem, upstreamJSON, withLocalMM } from '../proxy'
export const dynamic = 'force-dynamic'
export async function POST(request: Request) {
  return withLocalMM(request, async (origin) => {
    const filename = filenameSchema.safeParse(new URL(request.url).searchParams.get('filename'))
    if (
      !filename.success ||
      request.headers.get('content-type')?.split(';')[0] !== 'application/octet-stream'
    )
      throw new ProxyProblem(400)
    const rawLength = request.headers.get('content-length')
    if (!rawLength) throw new ProxyProblem(411)
    if (!/^\d+$/.test(rawLength)) throw new ProxyProblem(400)
    const length = Number(rawLength)
    if (!Number.isSafeInteger(length) || length > PROJECT_UPLOAD_CAP) throw new ProxyProblem(413)
    if (length < 1 || !request.body) throw new ProxyProblem(400)
    const library = await upstreamJSON(origin, '/library', librarySchema)
    if (length > library.limits.max_upload_bytes) throw new ProxyProblem(413)
    const extension = filename.data.split('.').at(-1)?.toLowerCase()
    if (!extension || !library.limits.supported_extensions.includes(extension))
      throw new ProxyProblem(415)
    // Stream with an exact declared length; reject excess/truncated bytes without buffering a whole book in Next.
    let received = 0
    let streamInvalid = false
    const body = request.body.pipeThrough(
      new TransformStream<Uint8Array, Uint8Array>({
        transform(chunk, controller) {
          received += chunk.byteLength
          if (received > length) {
            streamInvalid = true
            throw new ProxyProblem(400)
          }
          controller.enqueue(chunk)
        },
        flush() {
          if (received !== length) {
            streamInvalid = true
            throw new ProxyProblem(400)
          }
        },
      }),
    )
    try {
      return jsonResponse(
        await upstreamJSON(
          origin,
          `/library/uploads?filename=${encodeURIComponent(filename.data)}`,
          uploadResponseSchema,
          {
            method: 'POST',
            headers: {
              'Content-Type': 'application/octet-stream',
              'Content-Length': String(length),
            },
            body,
            duplex: 'half',
            signal: AbortSignal.any([request.signal, AbortSignal.timeout(120_000)]),
          },
        ),
      )
    } catch (error) {
      if (streamInvalid) throw new ProxyProblem(400)
      throw error
    }
  })
}
