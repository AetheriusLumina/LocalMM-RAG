import { operatorCredentials, serviceHeaders } from '../../library/operator'
import { resolveLocalBackendUrl } from '@/app/components/localmm-chat/backend-url'
import { codexCatalogSchema } from '@/app/components/localmm-chat/codex-settings'
import { getQueryClient } from '@/app/get-query-client'
import { serverUserProfileQueryOptions } from '@/features/account-profile/server'
import '@/service/console/server'

export const dynamic = 'force-dynamic'

export async function GET() {
  // Reuse the existing session transport; no auth file or raw credential is exposed.
  try {
    const account = await getQueryClient().query(serverUserProfileQueryOptions())
    const pairing = operatorCredentials()
    if (pairing && account?.profile?.id !== pairing.owner)
      return Response.json({ error: 'Private library' }, { status: 403 })
  } catch {
    return Response.json(
      { error: 'Dify sign-in required' },
      { status: 401, headers: { 'Cache-Control': 'no-store' } },
    )
  }
  try {
    const origin = resolveLocalBackendUrl(process.env.LOCALMM_BACKEND_URL)
    const response = await fetch(`${origin}/codex/models`, {
      ...(process.env.LOCALMM_ACCESS_FILE ? { headers: serviceHeaders() } : {}),
      cache: 'no-store',
      signal: AbortSignal.timeout(20_000),
      redirect: 'error',
    })
    if (!response.ok) throw new Error('Catalog unavailable')
    const catalog = codexCatalogSchema.parse(await response.json())
    return Response.json(catalog, { headers: { 'Cache-Control': 'no-store' } })
  } catch {
    // Upstream logs may contain private paths, so only return a stable user-safe error.
    return Response.json(
      { error: 'Codex catalog unavailable' },
      { status: 503, headers: { 'Cache-Control': 'no-store' } },
    )
  }
}
