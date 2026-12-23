import { ConsoleContextProviders, ConsoleRuntimeProviders } from '@/app/(commonLayout)/providers'
import { LearningNoteDetail } from '@/app/components/localmm-chat/learning-note-detail'
export const dynamic = 'force-dynamic'
export default async function Page({ params }: { params: Promise<{ noteId: string }> }) {
  const { noteId } = await params
  return (
    <ConsoleRuntimeProviders>
      <ConsoleContextProviders>
        <LearningNoteDetail noteId={noteId} />
      </ConsoleContextProviders>
    </ConsoleRuntimeProviders>
  )
}
