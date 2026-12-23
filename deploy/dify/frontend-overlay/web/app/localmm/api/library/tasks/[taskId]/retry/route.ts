import * as z from 'zod'
import { taskIdSchema, taskResponseSchema } from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, ProxyProblem, smallJSON, upstreamJSON, withLocalMM } from '../../../proxy'
export const dynamic = 'force-dynamic'
export async function POST(request: Request, context: { params: Promise<{ taskId: string }> }) {
  return withLocalMM(request, async (origin) => {
    const id = taskIdSchema.safeParse((await context.params).taskId)
    if (!id.success) throw new ProxyProblem(400)
    await smallJSON(request, z.object({}))
    return jsonResponse(
      await upstreamJSON(origin, `/library/tasks/${id.data}/retry`, taskResponseSchema, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      }),
    )
  })
}
