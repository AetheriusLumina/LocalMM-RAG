import { requestControlSchema } from '@/app/components/localmm-chat/request-control'
import { requestProgressSchema } from '@/app/components/localmm-chat/request-progress'
import { jsonResponse, smallJSON, upstreamJSON, withLocalMM } from '../../library/proxy'
export const dynamic = 'force-dynamic'

export async function POST(request: Request) {
  return withLocalMM(request, async (origin) => {
    const control = await smallJSON(request, requestControlSchema)
    const result = await upstreamJSON(origin, '/chat/progress', requestProgressSchema, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(control),
    })
    return jsonResponse(result)
  })
}
