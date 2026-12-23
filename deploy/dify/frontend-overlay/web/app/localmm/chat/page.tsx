import { ConsoleContextProviders, ConsoleRuntimeProviders } from '@/app/(commonLayout)/providers'
import LocalMMChat from '@/app/components/localmm-chat'

export const dynamic = 'force-dynamic'

export default function Page() {
  // This private local surface runs the draft through the existing signed-in console session.
  // It deliberately does not publish or present the workflow editor.
  const appId = process.env.LOCALMM_APP_ID?.trim()
  if (!appId)
    return <main className="p-8">请先在 Dify 导入聊天应用，并为 Web 服务配置 LOCALMM_APP_ID。</main>
  return (
    <ConsoleRuntimeProviders>
      <ConsoleContextProviders>
        <LocalMMChat
          appId={appId}
          requireAdmission
          showPreviousChats={process.env.LOCALMM_HISTORY_ENABLED === 'true'}
        />
      </ConsoleContextProviders>
    </ConsoleRuntimeProviders>
  )
}
