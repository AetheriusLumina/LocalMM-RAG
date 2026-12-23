import * as z from 'zod'

export const IMAGE_UPLOAD_CAP = 12 * 1024 * 1024
export const IMAGE_COUNT_CAP = 3
export const attachmentIdSchema = z.string().regex(/^[0-9a-f]{32}$/)
export const imageFilenameSchema = z
  .string()
  .min(1)
  .max(180)
  .regex(/^[^/\\:\x00-\x1F\x7F]+\.(png|jpe?g|webp)$/i)
export const imageMediaSchema = z.enum(['image/png', 'image/jpeg', 'image/webp'])
export const attachmentSchema = z
  .object({
    id: attachmentIdSchema,
    filename: imageFilenameSchema,
    sha256: z.string().regex(/^[0-9a-f]{64}$/),
    bytes: z.number().int().positive().max(IMAGE_UPLOAD_CAP),
    width: z.number().int().positive(),
    height: z.number().int().positive(),
    media_type: imageMediaSchema,
    local_vision: z.boolean().optional(),
  })
  .refine((item) => item.width * item.height <= 32_000_000)
export const attachmentResponseSchema = z.object({ attachment: attachmentSchema })
export type ChatAttachment = z.infer<typeof attachmentSchema>
