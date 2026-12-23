import * as z from 'zod'
import { basePath } from '@/utils/var'

export const requestControlSchema = z
  .object({
    request_id: z.string().regex(/^[0-9a-f]{32}$/),
    cancel_token: z.string().regex(/^[0-9a-f]{64}$/),
  })
  .strict()
export type RequestControl = z.infer<typeof requestControlSchema>
export const cancellationAckSchema = z.object({
  status: z.enum(['cancel_requested', 'cancelled', 'completed']),
})

export function createRequestControl(): RequestControl {
  const randomHex = (size: number) =>
    Array.from(crypto.getRandomValues(new Uint8Array(size)), (byte) =>
      byte.toString(16).padStart(2, '0'),
    ).join('')
  // Kept only in this turn's transport/ref, never in history, model evidence,
  // URLs or localStorage. Acknowledgement still does not mean worker exit.
  return { request_id: randomHex(16), cancel_token: randomHex(32) }
}

export async function requestCancellation(control: RequestControl) {
  const response = await fetch(`${basePath}/localmm/api/chat/cancel`, {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    keepalive: true,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(control),
  })
  if (!response.ok) throw new Error('Cancellation unavailable')
  return cancellationAckSchema.parse(await response.json()).status
}

// The Web server checks the signed-in account before authorizing a single Dify turn.
export async function admitTurn(control: RequestControl) {
  const response = await fetch(`${basePath}/localmm/api/chat/admit`, {
    method: 'POST',
    credentials: 'same-origin',
    cache: 'no-store',
    signal: AbortSignal.timeout(12_000),
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(control),
  })
  if (!response.ok || (await response.json()).accepted !== true)
    throw new Error('Could not authorize this turn')
}
