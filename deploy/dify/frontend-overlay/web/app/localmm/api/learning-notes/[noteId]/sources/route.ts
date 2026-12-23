import { noteSources } from '@/app/components/localmm-chat/learning-note-contract'
import { jsonResponse, upstreamJSON } from '../../../library/proxy'
import { checkNoteIdentity, withNote } from '../../shared'
export const dynamic = 'force-dynamic'

export function GET(request: Request, context: { params: Promise<{ noteId: string }> }) {
  return withNote(request, context, async (origin, owner, id) => {
    const result = await upstreamJSON(
      origin,
      `/learning-notes/${id}/sources?owner=${owner}`,
      noteSources,
    )
    checkNoteIdentity(result, owner, id)
    return jsonResponse(result)
  })
}
