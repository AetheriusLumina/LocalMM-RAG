'use client'

import type { RequestControl } from './request-control'
import type { OnSend } from '@/app/components/base/chat/types'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useCallback, useId, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import Chat from '@/app/components/base/chat/chat'
import { useChat } from '@/app/components/base/chat/chat/hooks'
import { getLastAnswer } from '@/app/components/base/chat/utils'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import { WorkflowRunningStatus } from '@/app/components/workflow/types'
import { stopChatMessageResponding } from '@/service/debug'
import { AppearancePicker } from './appearance'
import { AttachmentComposer } from './attachment-composer'
import { CodexControls } from './codex-controls'
import { buildCodexInputs } from './codex-settings'
import { buildConversationContext, visibleAnswer } from './conversation-context'
import { ConversationHistory } from './conversation-history'
import { IngestionTasks } from './ingestion-tasks'
import { LibraryControls } from './library-controls'
import { admitTurn, createRequestControl, requestCancellation } from './request-control'
import { projectProgressDraft } from './request-progress'
import { RequestProgressStatus } from './request-progress-status'
import { ServiceLimits } from './service-limits'
import { TemporaryDocumentComposer } from './temporary-document-composer'
import { useAttachments } from './use-attachments'
import { useBackendStatus } from './use-backend-status'
import { useChatPalette } from './use-chat-palette'
import { useCodexSettings } from './use-codex-settings'
import { useLibrary } from './use-library'
import { useRequestProgress } from './use-request-progress'
import { useTemporaryDocuments } from './use-temporary-documents'
import styles from './workspace.module.css'

// The viewport is an external store: keep SSR stable and subscribe to resize,
// rather than copying breakpoint-derived state into an Effect.
const wideQuery = '(min-width: 1024px)'
function subscribeWide(callback: () => void) {
  if (typeof window.matchMedia !== 'function') return () => {}
  const query = window.matchMedia(wideQuery)
  query.addEventListener('change', callback)
  return () => query.removeEventListener('change', callback)
}
const getWide = () => typeof window !== 'undefined' && !!window.matchMedia?.(wideQuery).matches

export default function LocalMMChat({
  appId,
  showPreviousChats = false,
  requireAdmission = false,
}: {
  appId: string
  showPreviousChats?: boolean
  requireAdmission?: boolean
}) {
  const { t } = useTranslation()
  const { palette, setPalette } = useChatPalette()
  const settings = useCodexSettings()
  const attachments = useAttachments()
  const documents = useTemporaryDocuments()
  const imageBlocked =
    attachments.items.length > 0 &&
    (settings.allowOnline
      ? !settings.selectedModel?.inputModalities.includes('image')
      : !attachments.items.every(item => item.local_vision === true))
  const library = useLibrary()
  const wide = useSyncExternalStore(subscribeWide, getWide, () => false)
  const [sidebarOverride, setSidebarOverride] = useState<boolean | null>(null)
  const sidebarOpen = sidebarOverride ?? wide
  const sidebarId = useId()
  const scopeRef = useRef<HTMLDivElement>(null)
  const workspaceRef = useRef<HTMLElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const imagePickerRef = useRef<HTMLInputElement>(null)
  const documentPickerRef = useRef<HTMLInputElement>(null)
  const [adding, setAdding] = useState(false)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [waitingForBackend, setWaitingForBackend] = useState(false)
  const activeControlRef = useRef<RequestControl | null>(null)
  const [progressControl, setProgressControl] = useState<RequestControl | null>(null)
  const [cancelPending, setCancelPending] = useState(false)
  const [cancelFailed, setCancelFailed] = useState(false)
  const [stoppedMessageIds, setStoppedMessageIds] = useState<Set<string>>(() => new Set())
  const [selectedAnswerId, setSelectedAnswerId] = useState<string>()
  const backendStatus = useBackendStatus(waitingForBackend)
  const submitting = useRef(false)
  const [preparing, setPreparing] = useState(false)
  const [submissionError, setSubmissionError] = useState('')
  const contextScope = useRef({ key: '', start: 0 })
  const backendBlocked =
    preparing ||
    cancelPending ||
    (waitingForBackend &&
      (backendStatus.isFetching ||
        backendStatus.isError ||
        !backendStatus.data ||
        backendStatus.data.is_busy))
  const { chatList, isResponding, handleSend, handleStop, handleRestart } = useChat(
    undefined,
    { inputs: {}, inputsForm: [] },
    [],
    (taskId) => {
      // This stops the Dify stream; the status gate below tracks remaining backend work.
      void stopChatMessageResponding(appId, taskId).catch(() => {})
    },
  )
  const progressActive = isResponding && !waitingForBackend
  const progress = useRequestProgress(progressControl, progressActive)
  // A cached draft is stale as soon as a progress poll fails, including during retries.
  const progressFailed = progress.isError || progress.failureCount > 0
  const currentProgress =
    !progressFailed && progress.data?.forRequest === progressControl?.request_id
      ? progress.data?.snapshot
      : undefined
  const send = useCallback(
    async (query: string, files?: Parameters<OnSend>[1], replayAt?: number) => {
      if (
        submitting.current || isResponding || backendBlocked ||
        !library.selectionValid ||
        attachments.busy ||
        imageBlocked ||
        documents.blocked
      )
        return false
      setWaitingForBackend(false)
      const control = createRequestControl()
      const books = library.selection.length ? library.selection :
        (library.books || []).filter(b => b.default_search_enabled)
      const scopeKey = JSON.stringify([
        books.map(b => b.book_id + '/' + b.version).sort(), [...documents.ids].sort(),
      ])
      const start = contextScope.current.key === scopeKey ? contextScope.current.start : chatList.length
      const context = buildConversationContext(
        chatList.slice(start, replayAt), stoppedMessageIds, replayAt === undefined ? selectedAnswerId : undefined,
      )
      if (requireAdmission) {
        submitting.current = true
        setPreparing(true)
        try {
          await admitTurn(control)
        } catch {
          setSubmissionError('无法确认本次提问权限。请检查登录账号和本机服务后重试。')
          return false
        } finally {
          submitting.current = false
          setPreparing(false)
        }
      }
      setSubmissionError('')
      // Keep Dify's authenticated SSE and rendering. Only this app gains the extra inputs.
      return handleSend(
        `/apps/${appId}/advanced-chat/workflows/draft/run`,
        {
          query,
          files,
          inputs: buildCodexInputs(
            {
              book_selections_json: JSON.stringify(library.selection),
              request_control_json: JSON.stringify(control),
              ...(documents.ids.length
                ? { temporary_document_ids_json: JSON.stringify(documents.ids) }
                : {}),
              ...(attachments.ids.length
                ? { attachment_ids_json: JSON.stringify(attachments.ids) }
                : {}),
              ...(context.messages.length || context.omitted_messages
                ? { conversation_context_json: JSON.stringify(context) }
                : {}),
            },
            settings.selection,
            settings.allowOnline,
          ),
          parent_message_id: getLastAnswer(chatList)?.id,
        },
        {
          isPublicAPI: false,
          onSendAccepted: () => {
            contextScope.current = { key: scopeKey, start }
            activeControlRef.current = control
            setProgressControl(control)
            // handleSend returns a Promise<boolean>; only this synchronous
            // accepted callback establishes that a new turn actually began.
            setSelectedAnswerId(undefined)
          },
          onAnswerDelivered: (content) => {
            setProgressControl(null)
            // A successful SSE can still deliver a backend error. Consume the
            // queue only for an explicit answer/partial terminal contract.
            if (
              /\r?\n\r?\n<!-- localmm-delivery:v1:(?:answered|partial) -->$/.test(content.trim()) &&
              attachments.ids.length
            )
              attachments.clearSent(attachments.ids)
          },
        },
      )
    },
    [
      appId,
      isResponding,
      requireAdmission,
      library.books,
      handleSend,
      settings.selection,
      settings.allowOnline,
      backendBlocked,
      chatList,
      library.selection,
      library.selectionValid,
      stoppedMessageIds,
      selectedAnswerId,
      attachments,
      documents,
      imageBlocked,
    ],
  )
  // Keep the original workflow/source evidence in useChat; an interrupted display has no confirmed terminal status.
  const displayChatList = projectProgressDraft(chatList, currentProgress, progressActive).map(
    (item) => {
      const content = item.isAnswer && item.content ? visibleAnswer(item.content) : item.content
      if (stoppedMessageIds.has(item.id) && item.workflowProcess?.status === WorkflowRunningStatus.Running)
        return { ...item, content, workflowProcess: undefined }
      return content === item.content ? item : { ...item, content }
    },
  )
  const cancelActiveRequest = () => {
    const control = activeControlRef.current
    if (!control) return
    setCancelPending(true)
    setCancelFailed(false)
    // A global idle result can precede the old Dify request. Only a successful
    // ack establishes the tombstone that makes that early-stop race safe.
    void requestCancellation(control)
      .then(() => {
        setCancelPending(false)
        void backendStatus.refetch()
      })
      .catch(() => setCancelFailed(true))
  }
  const stopDisplay = () => {
    setProgressControl(null)
    const lastAnswer = getLastAnswer(chatList)
    if (lastAnswer) setStoppedMessageIds((ids) => new Set(ids).add(lastAnswer.id))
    setWaitingForBackend(true)
    cancelActiveRequest()
    handleStop()
  }
  const newChat = () => {
    if (backendBlocked || attachments.busy || documents.busy) return
    handleRestart()
    setSubmissionError('')
    contextScope.current = { key: '', start: 0 }
    setWaitingForBackend(false)
    setStoppedMessageIds(new Set())
    setSelectedAnswerId(undefined)
    activeControlRef.current = null
    setProgressControl(null)
    attachments.reset()
    documents.reset()
  }

  return (
    <main
      ref={workspaceRef}
      className={styles.workspace}
      data-empty={!chatList.length}
      data-palette={palette}
    >
      <header className={styles.header}>
        <div className="flex min-w-0 items-center gap-2">
          <Button
            size="small"
            variant="ghost"
            aria-label={t(($) => $['localmm.libraryTitle'], { ns: 'share' })}
            aria-controls={sidebarId}
            aria-expanded={sidebarOpen}
            onClick={() => setSidebarOverride(!sidebarOpen)}
          >
            <i aria-hidden="true" className="i-ri-layout-left-line size-[19px] shrink-0" />
          </Button>
          <span className={styles.brandIcon}>
            <i aria-hidden="true" className="i-ri-book-open-line size-[19px] shrink-0" />
          </span>
          <h1 className={styles.brand}>LocalMM-RAG</h1>
          <span className={styles.partner}>
            <DifyLogo alt="Dify" size="small" />
          </span>
        </div>
        <div className={styles.headerActions}>
          <AppearancePicker palette={palette} onChange={setPalette} />
          <Button
            size="small"
            variant="ghost"
            aria-label={t(($) => $['chat.newChat'], { ns: 'share' })}
            onClick={newChat}
            disabled={isResponding || backendBlocked || attachments.busy || documents.busy}
          >
            <i aria-hidden="true" className="i-ri-add-line size-[16px] shrink-0" />
            <span className={styles.newChatLabel}>
              {t(($) => $['chat.newChat'], { ns: 'share' })}
            </span>
          </Button>
        </div>
      </header>
      <div className="flex min-h-0 min-w-0 grow flex-col lg:flex-row">
        <aside
          id={sidebarId}
          hidden={!sidebarOpen}
          aria-label={t(($) => $['localmm.libraryTitle'], { ns: 'share' })}
          className={styles.sidebar}
        >
          <div className="flex min-h-full flex-col">
            <div ref={scopeRef} tabIndex={-1} className={styles.shelf}>
              <h2 className={styles.shelfHeading}>
                <i aria-hidden="true" className="i-ri-folder-open-line size-[19px] shrink-0" />
                {t(($) => $['localmm.libraryTitle'], { ns: 'share' })}
                {library.query.isSuccess && <span>{library.books.length}</span>}
              </h2>
              <LibraryControls
                library={library}
                responding={isResponding}
                fileInputRef={fileInputRef}
                uploadOpen={uploadOpen}
                onUploadOpenChange={setUploadOpen}
              />
            </div>
            {showPreviousChats && (
              <a
                className={styles.historyLink}
                href="/localmm/history"
                target="_blank"
                rel="noopener noreferrer"
              >
                <i aria-hidden="true" className="i-ri-history-line size-[16px] shrink-0" />
                {t(($) => $['localmm.previousChats'], { ns: 'share' })}
              </a>
            )}
            <ConversationHistory
              key={chatList[0]?.id ?? 'empty'}
              items={chatList}
              stopped={stoppedMessageIds}
              selectedAnswerId={selectedAnswerId}
              onSelect={setSelectedAnswerId}
              disabled={isResponding || backendBlocked || attachments.busy}
            />
            <div className="mt-auto space-y-3 border-t border-divider-subtle p-3">
              <IngestionTasks library={library} />
              <details>
                <summary className="cursor-pointer px-2 system-xs-regular text-text-tertiary focus-visible:ring-2 focus-visible:ring-state-accent-solid">
                  {t(($) => $['localmm.modelDetails'], { ns: 'share' })}
                </summary>
                <div className="space-y-2 p-2 system-xs-regular text-text-tertiary">
                  <Button
                    size="small"
                    variant="ghost"
                    disabled={settings.catalog.isFetching}
                    onClick={() => {
                      void settings.catalog.refetch()
                    }}
                  >
                    {t(($) => $['localmm.refresh'], { ns: 'share' })}
                  </Button>
                  <ServiceLimits />
                </div>
              </details>
            </div>
          </div>
        </aside>
        <div className={styles.conversation}>
          {submissionError && <p role="alert">{submissionError}</p>}
          <Chat
            chatList={displayChatList}
            isResponding={isResponding}
            onSend={(query, files) => send(query, files)}
            allowAttachmentOnly={attachments.ids.length > 0 && !imageBlocked}
            showRegenerate
            onRegenerate={isResponding || backendBlocked ? undefined : (item) => {
              const index = chatList.findIndex(row => row.id === item.id)
              const previous = chatList[index - 1]
              if (!previous || previous.isAnswer) return
              // Append a fresh turn, preserve old citations, never auto-resend an attachment.
              void send(previous.content, undefined, index - 1)
            }}
            onStopResponding={stopDisplay}
            noStopResponding
            inputDisabled={
              backendBlocked ||
              !library.selectionValid ||
              attachments.busy ||
              imageBlocked ||
              documents.blocked
            }
            inputPlaceholder={t(($) => $['localmm.composerPlaceholder'], { ns: 'share' })}
            inputPlaceholderBotName="LocalMM-RAG"
            chatContainerInnerClassName={styles.readingColumn}
            chatAnswerContainerInner="w-full max-w-none"
            chatFooterClassName={styles.footer}
            chatFooterInnerClassName={styles.composerColumn}
            hideAvatar
            hideProcessDetail
            disableFeedback
            composerToolbar={
              <div>
                {selectedAnswerId && (
                  <div
                    role="status"
                    className="flex items-center justify-between gap-2 px-2 system-xs-regular text-text-accent"
                  >
                    <span>{t(($) => $['localmm.historySelected'], { ns: 'share' })}</span>
                    <Button
                      size="small"
                      variant="ghost"
                      onClick={() => setSelectedAnswerId(undefined)}
                      disabled={isResponding || backendBlocked}
                    >
                      {t(($) => $['localmm.historyClear'], { ns: 'share' })}
                    </Button>
                  </div>
                )}
                <div className={styles.tools}>
                  <Popover open={adding} onOpenChange={setAdding}>
                    <PopoverTrigger
                      render={
                        <button
                          type="button"
                          className={styles.add}
                          aria-label={t(($) => $['localmm.addMaterial'], { ns: 'share' })}
                        />
                      }
                    >
                      <i aria-hidden="true" className="i-ri-add-line size-[21px] shrink-0" />
                    </PopoverTrigger>
                    <PopoverContent placement="top-start" sideOffset={10} className={styles.menu}>
                      {documents.limits.isSuccess && (
                        <button
                          type="button"
                          disabled={
                            isResponding ||
                            backendBlocked ||
                            documents.busy ||
                            documents.items.length >= 3
                          }
                          onClick={() => {
                            setAdding(false)
                            documentPickerRef.current?.click()
                          }}
                        >
                          <i
                            aria-hidden="true"
                            className="i-ri-attachment-2 size-[18px] shrink-0"
                          />
                          {t(($) => $['localmm.thisChatFile'], { ns: 'share' })}
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={isResponding || backendBlocked || attachments.busy}
                        onClick={() => {
                          setAdding(false)
                          imagePickerRef.current?.click()
                        }}
                      >
                        <i aria-hidden="true" className="i-ri-image-line size-[18px] shrink-0" />
                        {t(($) => $['localmm.addImages'], { ns: 'share' })}
                      </button>
                      <button
                        type="button"
                        disabled={!library.query.isSuccess || library.upload.isPending}
                        onClick={() => {
                          setAdding(false)
                          setSidebarOverride(true)
                          setUploadOpen(true)
                          fileInputRef.current?.click()
                        }}
                      >
                        <i aria-hidden="true" className="i-ri-upload-2-line size-[18px] shrink-0" />
                        {t(($) => $['localmm.uploadToLibrary'], { ns: 'share' })}
                      </button>
                    </PopoverContent>
                  </Popover>
                  <Popover>
                    <PopoverTrigger
                      render={
                        <button
                          type="button"
                          className={styles.mode}
                          aria-label={t(($) => $['localmm.answerOptions'], { ns: 'share' })}
                        />
                      }
                    >
                      <span className={styles.dot} />
                      {t(
                        ($) => $[settings.allowOnline ? 'localmm.localFirst' : 'localmm.localOnly'],
                        { ns: 'share' },
                      )}
                      <i
                        aria-hidden="true"
                        className="i-ri-arrow-down-s-line size-[15px] shrink-0"
                      />
                    </PopoverTrigger>
                    <PopoverContent placement="top-end" sideOffset={10} className={styles.settings}>
                      <h3>{t(($) => $['localmm.answerOptions'], { ns: 'share' })}</h3>
                      <CodexControls settings={settings} />
                    </PopoverContent>
                  </Popover>
                </div>
                <AttachmentComposer
                  pickerRef={imagePickerRef}
                  queue={attachments}
                  disabled={isResponding || backendBlocked}
                />
                <TemporaryDocumentComposer
                  pickerRef={documentPickerRef}
                  documents={documents}
                  disabled={isResponding || backendBlocked}
                />
                {!settings.allowOnline && attachments.items.length > 0 && !imageBlocked && (
                <p className="system-xs-regular text-text-secondary">
                  图片仅交给本机模型。读图结果待核对，不会自动保存到学习笔记。
                </p>
              )}
              {imageBlocked && (
                  <p role="alert" className="system-xs-regular text-text-destructive">
                    {t(($) => $['localmm.imageModelRequired'], { ns: 'share' })}
                  </p>
                )}
              </div>
            }
            composerFooter={
              <div className="pointer-events-auto">
                {progressActive && (
                  <RequestProgressStatus progress={currentProgress} failed={progressFailed} />
                )}
                {isResponding && (
                  <div className="mt-2 flex justify-center">
                    <Button size="small" onClick={stopDisplay}>
                      {t(($) => $['localmm.stopDisplay'], { ns: 'share' })}
                    </Button>
                  </div>
                )}
                {waitingForBackend && (
                  <div className="mt-2 flex items-center justify-center gap-2 px-1">
                    <p
                      role={cancelFailed || backendStatus.isError ? 'alert' : 'status'}
                      className="system-xs-regular text-text-tertiary"
                    >
                      {t(
                        ($) =>
                          $[
                            cancelFailed
                              ? 'localmm.cancelUnconfirmed'
                              : backendStatus.isError
                                ? 'localmm.statusError'
                                : backendBlocked
                                  ? 'localmm.backendBusy'
                                  : 'localmm.backendIdle'
                          ],
                        { ns: 'share' },
                      )}
                    </p>
                    {backendBlocked && (
                      <Button
                        size="small"
                        variant="ghost"
                        disabled={!cancelFailed && backendStatus.isFetching}
                        onClick={() => {
                          if (cancelFailed) cancelActiveRequest()
                          else void backendStatus.refetch()
                        }}
                      >
                        {t(($) => $[cancelFailed ? 'localmm.retryCancel' : 'localmm.retryStatus'], {
                          ns: 'share',
                        })}
                      </Button>
                    )}
                  </div>
                )}
              </div>
            }
            chatNode={
              !chatList.length ? (
                <section className={styles.welcome}>
                  <div className={styles.atlas} aria-hidden="true">
                    <i />
                    <i />
                    <i />
                    <span>
                      <i aria-hidden="true" className="i-ri-book-open-line size-[29px] shrink-0" />
                    </span>
                  </div>
                  <h2>{t(($) => $['localmm.welcomeTitle'], { ns: 'share' })}</h2>
                  <p>{t(($) => $['localmm.welcomeBody'], { ns: 'share' })}</p>
                  <div className={styles.actions}>
                    <button
                      type="button"
                      onClick={() => {
                        setSidebarOverride(true)
                        requestAnimationFrame(() => scopeRef.current?.focus())
                      }}
                    >
                      <i
                        aria-hidden="true"
                        className="i-ri-folder-open-line size-[16px] shrink-0"
                      />
                      {t(($) => $['localmm.libraryScope'], { ns: 'share' })}
                    </button>
                    <button
                      type="button"
                      onClick={() => workspaceRef.current?.querySelector('textarea')?.focus()}
                    >
                      <i aria-hidden="true" className="i-ri-quill-pen-line size-[16px] shrink-0" />
                      {t(($) => $['localmm.writeQuestion'], { ns: 'share' })}
                    </button>
                  </div>
                </section>
              ) : undefined
            }
          />
        </div>
      </div>
    </main>
  )
}
