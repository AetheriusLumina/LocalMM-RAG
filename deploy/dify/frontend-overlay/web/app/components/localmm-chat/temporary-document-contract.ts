import * as z from 'zod'

export const temporaryDocumentId = z.string().regex(/^[0-9a-f]{32}$/)
export const temporaryDocument = z.object({
  id: temporaryDocumentId,
  filename: z.string().min(1).max(255),
  stage: z.enum(['queued', 'parsing', 'normalizing', 'indexing', 'ready', 'failed', 'interrupted']),
  source_scope: z.literal('temporary_document'),
  error_message: z.string().optional(),
})
export const temporaryDocumentResponse = z.object({ document: temporaryDocument })
export const temporaryDocumentLimits = z.object({
  limits: z.object({
    max_pdf_bytes: z.number().int().positive(),
    max_native_bytes: z.number().int().positive(),
    max_documents: z.number().int().min(1).max(3),
    supported_extensions: z.array(z.enum(['pdf', 'docx', 'md'])),
  }),
})
export type TemporaryDocument = z.infer<typeof temporaryDocument>
export const documentActive = (item: TemporaryDocument) =>
  ['queued', 'parsing', 'normalizing', 'indexing'].includes(item.stage)
