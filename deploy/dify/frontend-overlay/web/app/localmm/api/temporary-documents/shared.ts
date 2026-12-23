import { noteActor } from '@/app/components/localmm-chat/learning-note-contract'
import { ProxyProblem, withLocalMM } from '../library/proxy'

export function withTemporaryOwner(
  request: Request,
  operation: (origin: string, owner: string) => Promise<Response>,
) {
  return withLocalMM(request, async (origin, ownerId) => {
    const owner = noteActor.safeParse(ownerId)
    if (!owner.success) throw new ProxyProblem(401)
    return operation(origin, owner.data)
  })
}
