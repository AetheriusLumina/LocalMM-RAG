import { z } from 'zod'
import { bookSchema } from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, smallJSON, upstreamJSON, withLocalMM } from '../proxy'

const target = bookSchema.pick({ book_id: true, version: true, source_sha256: true }).strict()
export async function POST(request: Request) {
  return withLocalMM(request, async origin => {
    const selected = await smallJSON(request, target)
    const result = await upstreamJSON(origin, '/library/remove', z.object({
      removed: z.literal(true), cleanup_pending: z.boolean(),
    }), {
      method: 'POST',
      body: JSON.stringify(selected),
      headers: { 'Content-Type': 'application/json' },
    })
    return jsonResponse(result)
  })
}
