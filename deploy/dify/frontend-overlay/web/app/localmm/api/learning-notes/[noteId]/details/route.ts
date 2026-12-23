import { noteDetail, reviewInput } from '@/app/components/localmm-chat/learning-note-contract'
import { jsonResponse, smallJSON, upstreamJSON } from '../../../library/proxy'
import { checkNoteIdentity, withNote } from '../../shared'
export const dynamic = 'force-dynamic'
type Context = { params: Promise<{ noteId: string }> }

export function GET(request: Request, context: Context) {
  return withNote(request, context, async (origin, owner, id) => {
    const note = await upstreamJSON(origin, `/learning-notes/${id}?owner=${owner}`, noteDetail)
    checkNoteIdentity(note, owner, id)
    return jsonResponse(note)
  })
}
export function POST(request: Request, context: Context) {
  return withNote(request, context, async (origin, owner, id) => {
    const input = await smallJSON(request, reviewInput)
    const note = await upstreamJSON(origin, `/learning-notes/${id}/reviews`, noteDetail, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...input, owner_id: owner }),
    })
    checkNoteIdentity(note, owner, id)
    return jsonResponse(note)
  })
}
