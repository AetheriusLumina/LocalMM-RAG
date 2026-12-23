import * as z from 'zod'

// Missing status information must never unlock another request after stopping display.
export const backendStatusSchema = z.object({ status: z.literal('ready'), is_busy: z.boolean() })
