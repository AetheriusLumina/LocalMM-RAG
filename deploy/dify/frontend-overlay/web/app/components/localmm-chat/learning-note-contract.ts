import { z } from 'zod'

export const noteActor = z.string().regex(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/)
export const noteIdentifier = z.string().regex(/^[0-9a-f]{32}$/)
export const reviewInput = z
  .object({
    action: z.enum(['flag', 'withdraw', 'restore']),
    comment: z.string().trim().min(1).max(2000),
    expected_revision: z.number().int().min(0).max(63),
    request_id: noteIdentifier,
  })
  .strict()
export const noteDetail = z.object({
  owner_id: noteActor,
  note_id: noteIdentifier,
  question: z.string().max(1000),
  markdown: z.string().max(300000),
  study_excerpt: z.string().min(1).max(200000).optional(),
  state: z.enum(['draft', 'pending']),
  review: z.object({
    revision: z.number().int().min(0).max(64),
    status: z.enum(['active', 'flagged', 'withdrawn']),
    events: z
      .array(
        z.object({
          revision: z.number().int().min(1).max(64),
          note_id: noteIdentifier,
          action: z.enum(['flag', 'withdraw', 'restore']),
          comment: z.string().max(2000),
          created: z.number().finite(),
        }),
      )
      .max(64),
  }),
})
export const noteSources = z.object({
  owner_id: noteActor,
  note_id: noteIdentifier,
  sources: z
    .array(
      z.object({
        chunk_id: z.string(),
        book_title: z.string(),
        pdf_pages: z.tuple([z.number().int().positive(), z.number().int().positive()]),
        text: z.string().max(200000),
        locator_kind: z.string().optional(),
        candidate_pdf_pages: z.array(z.number().int().positive()).max(1000).optional(),
      }),
    )
    .max(32),
})
