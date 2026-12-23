import * as z from 'zod'

// This project service is outside Dify's generated console API. Unknown fields are stripped at both boundaries.
// Upper bound for this adapter; a smaller configured backend cap still wins.
export const PROJECT_UPLOAD_CAP = 200 * 1024 * 1024
export const taskIdSchema = z.string().regex(/^[0-9a-f]{32}$/)
const slug = z.string().regex(/^[a-z0-9][\w.-]{0,95}$/i)
const timestamp = z.iso.datetime({ offset: true })
export const filenameSchema = z
  .string()
  .min(1)
  .max(255)
  .regex(/^[^/\\:]+$/)
  .refine((value) => !Array.from(value).some((char) => char.charCodeAt(0) < 32))
export const bookSchema = z.object({
  book_id: slug,
  version: slug,
  title: z.string(),
  library_id: slug,
  status: z.literal('ready'),
  source_sha256: z.string().regex(/^[0-9a-f]{64}$/),
  source_kind: z.string(),
  locator_kind: z.string(),
  default_search_enabled: z.boolean().default(true),
})
export const taskSchema = z.object({
  task_id: taskIdSchema,
  stage: z.enum(['queued', 'parsing', 'normalizing', 'indexing', 'ready', 'failed', 'interrupted']),
  title: z.string(),
  library_id: slug,
  upload_id: taskIdSchema,
  filename: filenameSchema,
  attempt: z.number().int().positive(),
  parent_task_id: taskIdSchema.nullish(),
  created_at: timestamp,
  updated_at: timestamp,
  error_code: z.string().nullish(),
  error_message: z.string().nullish(),
  book_id: slug.nullish(),
  version: slug.nullish(),
})
export const librarySchema = z.object({
  books: z.array(bookSchema),
  tasks: z.array(taskSchema),
  limits: z.object({
    max_upload_bytes: z.number().int().positive(),
    supported_extensions: z.array(z.string().regex(/^[a-z0-9]+$/)),
  }),
})
export const uploadResponseSchema = z.object({
  upload: z.object({
    upload_id: taskIdSchema,
    filename: filenameSchema,
    extension: z.string().regex(/^[a-z0-9]+$/),
    bytes: z.number().int().positive(),
    sha256: z.string().regex(/^[0-9a-f]{64}$/),
  }),
})
export const taskResponseSchema = z.object({ task: taskSchema })
export const createTaskSchema = z.object({
  upload_id: taskIdSchema,
  title: z.string().trim().min(1).max(200),
  library_id: z.literal('default'),
  tier: z.literal('auto'),
})
const quotaNumber = z.number().nonnegative().nullish()
export const serviceLimitsSchema = z.object({
  updated_at: timestamp,
  services: z.array(
    z.object({
      id: z.enum(['codex', 'mineru', 'local']),
      label: z.string(),
      status: z.enum(['available', 'unavailable', 'stale']),
      mode: z.enum(['local', 'cloud']),
      windows: z
        .array(
          z.object({
            label: z.string(),
            used_percent: quotaNumber,
            remaining_percent: quotaNumber,
            resets_at: z.number().int().nonnegative().nullish(),
            window_minutes: z.number().int().nonnegative().nullish(),
          }),
        )
        .nullish(),
      limits: z.object({
        max_file_size_bytes: quotaNumber,
        max_pages_per_file: quotaNumber,
        max_files_per_job: quotaNumber,
        max_concurrent_jobs: quotaNumber,
      }),
      message: z.string().optional(),
      updated_at: timestamp,
    }),
  ),
})
export type Library = z.infer<typeof librarySchema>
export type Book = z.infer<typeof bookSchema>
export type IngestionTask = z.infer<typeof taskSchema>
export type BookSelection = Pick<Book, 'book_id' | 'version'>
export const isActiveTask = (task: IngestionTask) =>
  ['queued', 'parsing', 'normalizing', 'indexing'].includes(task.stage)
export const bookKey = (book: BookSelection) => `${book.book_id}/${book.version}`
export const formatMiB = (bytes: number) => `${Number((bytes / 1048576).toFixed(2))} MiB`
