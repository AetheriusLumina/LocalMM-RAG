import { serviceHeaders } from '../../library/operator'
import {
  attachmentIdSchema,
  IMAGE_UPLOAD_CAP,
  imageMediaSchema,
} from '@/app/components/localmm-chat/attachment-contract'
import { ProxyProblem, withLocalMM } from '../../library/proxy'
export const dynamic = 'force-dynamic'

export async function GET(
  request: Request,
  context: { params: Promise<{ attachmentId: string }> },
) {
  return withLocalMM(request, async (origin) => {
    const id = attachmentIdSchema.safeParse((await context.params).attachmentId)
    if (!id.success) throw new ProxyProblem(400)
    const response = await fetch(`${origin}/chat-attachments/${id.data}`, {
      ...(process.env.LOCALMM_ACCESS_FILE ? { headers: serviceHeaders() } : {}),
      cache: 'no-store',
      redirect: 'error',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(30_000)]),
    })
    if (!response.ok) throw new ProxyProblem(response.status === 409 ? 409 : 503)
    const media = imageMediaSchema.safeParse(response.headers.get('content-type')?.split(';')[0])
    if (!media.success) throw new ProxyProblem(503)
    const bytes = await response.arrayBuffer()
    if (!bytes.byteLength || bytes.byteLength > IMAGE_UPLOAD_CAP) throw new ProxyProblem(503)
    return new Response(bytes, {
      headers: {
        'Content-Type': media.data,
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      },
    })
  })
}
