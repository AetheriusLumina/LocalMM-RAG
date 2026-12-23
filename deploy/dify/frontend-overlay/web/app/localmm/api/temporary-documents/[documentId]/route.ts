import {
  temporaryDocumentId,
  temporaryDocumentResponse,
} from '@/app/components/localmm-chat/temporary-document-contract'
import { jsonResponse, ProxyProblem, upstreamJSON } from '../../library/proxy'
import { withTemporaryOwner } from '../shared'
export const dynamic = 'force-dynamic'

export function GET(request: Request, context: { params: Promise<{ documentId: string }> }) {
  return withTemporaryOwner(request, async (origin, owner) => {
    const id = temporaryDocumentId.safeParse((await context.params).documentId)
    if (!id.success) throw new ProxyProblem(400)
    const result = await upstreamJSON(
      origin,
      `/temporary-documents/${id.data}`,
      temporaryDocumentResponse,
      { headers: { 'X-LocalMM-Owner': owner } },
    )
    if (result.document.id !== id.data) throw new ProxyProblem(409)
    return jsonResponse(result)
  })
}
