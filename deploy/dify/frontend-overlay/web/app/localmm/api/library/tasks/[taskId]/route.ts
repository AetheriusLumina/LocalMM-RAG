import { taskIdSchema, taskResponseSchema } from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, ProxyProblem, upstreamJSON, withLocalMM } from '../../proxy'
export const dynamic = 'force-dynamic'
export async function GET(request: Request, context: { params: Promise<{ taskId: string }> }) {
  return withLocalMM(request, async (origin) => {
    const id = taskIdSchema.safeParse((await context.params).taskId)
    if (!id.success) throw new ProxyProblem(400)
    return jsonResponse(await upstreamJSON(origin, `/library/tasks/${id.data}`, taskResponseSchema))
  })
}
