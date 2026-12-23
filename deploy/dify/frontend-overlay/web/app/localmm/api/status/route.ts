import { backendStatusSchema } from '@/app/components/localmm-chat/backend-status'
import { resolveLocalBackendUrl } from '@/app/components/localmm-chat/backend-url'
import { getQueryClient } from '@/app/get-query-client'
import { serverUserProfileQueryOptions } from '@/features/account-profile/server'
import '@/service/console/server'

export const dynamic = 'force-dynamic'

export async function GET() {
  try {
    await getQueryClient().query(serverUserProfileQueryOptions())
  } catch {
    return Response.json(
      { error: 'Dify sign-in required' },
      { status: 401, headers: { 'Cache-Control': 'no-store' } },
    )
  }
  try {
    const origin = resolveLocalBackendUrl(process.env.LOCALMM_BACKEND_URL)
    const response = await fetch(`${origin}/health`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
      redirect: 'error',
    })
    if (!response.ok) throw new Error('Backend status unavailable')
    // Whitelist the two operational fields; model/corpus fingerprints stay on the backend.
    return Response.json(backendStatusSchema.parse(await response.json()), {
      headers: { 'Cache-Control': 'no-store' },
    })
  } catch {
    return Response.json(
      { error: 'Backend status unavailable' },
      { status: 503, headers: { 'Cache-Control': 'no-store' } },
    )
  }
}
