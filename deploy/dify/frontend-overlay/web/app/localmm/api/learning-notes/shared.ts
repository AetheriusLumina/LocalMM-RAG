import { noteActor, noteIdentifier } from '@/app/components/localmm-chat/learning-note-contract'
import { ProxyProblem, withLocalMM } from '../library/proxy'

type Context = { params: Promise<{ noteId: string }> }
export function withNote(
  request: Request,
  context: Context,
  operation: (origin: string, owner: string, id: string) => Promise<Response>,
) {
  return withLocalMM(request, async (origin, ownerId) => {
    const owner = noteActor.safeParse(ownerId)
    const id = noteIdentifier.safeParse((await context.params).noteId)
    if (!owner.success) throw new ProxyProblem(401)
    if (!id.success) throw new ProxyProblem(400)
    return operation(origin, owner.data, id.data)
  })
}
export function checkNoteIdentity(
  value: { owner_id: string; note_id: string },
  owner: string,
  id: string,
) {
  if (value.owner_id !== owner || value.note_id !== id) throw new ProxyProblem(403)
}
