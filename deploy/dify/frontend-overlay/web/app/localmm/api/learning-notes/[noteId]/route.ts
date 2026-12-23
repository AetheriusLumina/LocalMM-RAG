import { z } from 'zod'
import { ProxyProblem, upstreamJSON, withLocalMM } from '../../library/proxy'
export const dynamic = 'force-dynamic'

const actor = z.string().regex(/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/)
const identifier = z.string().regex(/^[0-9a-f]{32}$/)
const noteSchema = z.object({
  owner_id: actor,
  note_id: identifier,
  state: z.enum(['draft', 'pending']),
  markdown: z.string().max(300000),
})

export async function GET(request: Request, context: { params: Promise<{ noteId: string }> }) {
  return withLocalMM(request, async (origin, ownerId) => {
    const owner = actor.safeParse(ownerId)
    if (!owner.success) throw new ProxyProblem(401)
    const noteId = identifier.safeParse((await context.params).noteId)
    if (!noteId.success) throw new ProxyProblem(400)
    // Owner is derived from Dify's authenticated server profile. Browser query
    // parameters, MD content, and the model never choose this permission.
    const note = await upstreamJSON(
      origin,
      `/learning-notes/${noteId.data}?owner=${owner.data}`,
      noteSchema,
    )
    if (note.owner_id !== owner.data || note.note_id !== noteId.data) throw new ProxyProblem(403)
    return new Response(note.markdown, {
      headers: {
        'Content-Type': 'text/markdown; charset=utf-8',
        'Content-Disposition': `attachment; filename="localmm-note-${note.note_id}.md"`,
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
        'Referrer-Policy': 'no-referrer',
      },
    })
  })
}
