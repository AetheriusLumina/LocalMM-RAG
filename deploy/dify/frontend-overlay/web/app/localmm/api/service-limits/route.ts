import { serviceLimitsSchema } from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, upstreamJSON, withLocalMM } from '../library/proxy'
export const dynamic = 'force-dynamic'
export async function GET() {
  return withLocalMM(undefined, async (origin) =>
    jsonResponse(await upstreamJSON(origin, '/service-limits', serviceLimitsSchema)),
  )
}
