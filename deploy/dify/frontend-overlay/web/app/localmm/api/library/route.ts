import { librarySchema } from '@/app/components/localmm-chat/library-contract'
import { jsonResponse, upstreamJSON, withLocalMM } from './proxy'
export const dynamic = 'force-dynamic'
export async function GET() {
  return withLocalMM(undefined, async (origin) =>
    jsonResponse(await upstreamJSON(origin, '/library', librarySchema)),
  )
}
