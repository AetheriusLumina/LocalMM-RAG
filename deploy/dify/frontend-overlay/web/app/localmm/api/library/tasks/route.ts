import {
  createTaskSchema,
  taskResponseSchema,
} from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, smallJSON, upstreamJSON, withLocalMM } from '../proxy'
export const dynamic = 'force-dynamic'
export async function POST(request: Request) {
  return withLocalMM(request, async (origin) => {
    const body = await smallJSON(request, createTaskSchema)
    return jsonResponse(
      await upstreamJSON(origin, '/library/tasks', taskResponseSchema, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      }),
    )
  })
}
