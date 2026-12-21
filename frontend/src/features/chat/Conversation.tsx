import { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ApiError } from '@/api/client'
import { ChatIcon } from '@/components/icons'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/auth-context'
import { UploadList } from '@/features/documents/UploadArea'
import { useUploads } from '@/features/documents/upload-context'
import { useDocuments } from '@/features/documents/useDocuments'
import { PageCard, PageTitle } from '@/layout/PageCard'
import { shorten } from '@/lib/format'
import { getInitials } from '@/lib/initials'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { usePageTitle } from '@/lib/usePageTitle'
import { useChat, type Exchange } from './chat-context.ts'
import { Composer } from './Composer.tsx'
import { ExchangeView } from './ExchangeView.tsx'
import { mergeExchanges, toExchanges } from './saved-chat.ts'
import { SourcesColumn, SourcesDialog } from './SourcesPanel.tsx'
import { describeStep } from './steps.ts'
import { useSavedChat } from './useChats.ts'
import { useDeletedDocuments } from '@/features/documents/useDocuments'
import { useFollowBottom } from './useFollowBottom.ts'

function Welcome() {
  const { total } = useDocuments()
  const { canUpload, openFilePicker } = useUploads()
  const hasNone = total === 0
  if (hasNone && !canUpload) {
    return (
      <div className="m-auto flex flex-col items-center gap-3 py-8 text-center">
        <h2 className="text-xl font-semibold">No documents yet</h2>
        <p className="text-muted-foreground max-w-md">
          The owner of this demo has not added any documents yet.
        </p>
      </div>
    )
  }
  return (
    <div className="m-auto flex flex-col items-center gap-3 py-8 text-center">
      <h2 className="text-xl font-semibold">
        {hasNone ? 'Upload your first file' : 'What do you want to know?'}
      </h2>
      <p className="text-muted-foreground max-w-md">
        {hasNone
          ? 'A PDF, PNG, JPG or MP4. Then ask questions about it. The answers name their sources.'
          : 'Ask a question about your documents. The answers name their sources.'}
      </p>
      {hasNone && (
        <Button variant="outline" size="medium" onClick={openFilePicker}>
          Choose files
        </Button>
      )}
    </div>
  )
}

function LoadingProblem({ error, onRetry }: { error: Error; onRetry: () => void }) {
  // 422: the address has something that is not an ID at all.
  if (error instanceof ApiError && (error.status === 404 || error.status === 422)) {
    return (
      <div className="m-auto py-8 text-center">
        <h2 className="text-xl font-semibold">This chat does not exist</h2>
        <p className="text-muted-foreground mt-3">Choose another one, or start a new chat.</p>
      </div>
    )
  }
  return (
    <div className="flex flex-col items-start gap-3 py-[22px]">
      <Alert kind="error">{error.message}</Alert>
      <Button variant="outline" size="medium" onClick={onRetry}>
        Try again
      </Button>
    </div>
  )
}

/** Tells screen readers about the answer once, and not again with each piece of text. */
function describeProgress(exchange: Exchange | undefined): string {
  if (exchange?.status === 'running') {
    const step = exchange.steps?.at(-1)
    if (step) return describeStep(step) // each step once, when it arrives
    return exchange.steps ? 'The agent is working.' : 'Searching your documents.'
  }
  if (exchange?.status === 'stopped') return 'The answer was stopped.'
  if (exchange?.result?.metrics) return 'The answer is complete.' // not for saved answers
  return ''
}

/** The citation that was clicked. */
interface Selection {
  exchangeId: string
  number: number
  /** The newest exchange at that moment. */
  latestId: string | undefined
}

interface ConversationProps {
  chatId: string | null
  /** False if an answer is being written in another chat. */
  isCurrent: boolean
}

export function Conversation({ chatId, isCurrent }: ConversationProps) {
  const auth = useAuth()
  const { current } = useChat()
  const { isDraggingFiles } = useUploads()
  const deletedHere = useDeletedDocuments()
  const [selection, setSelection] = useState<Selection | null>(null)
  const [isColumnClosed, setIsColumnClosed] = useState(false)
  const isWide = useMediaQuery('(min-width: 1204px)') // three columns, as in the design

  const saved = useSavedChat(chatId, !(isCurrent && current.isNew))
  const exchanges = useMemo(() => {
    const earlier = toExchanges(saved.data?.pages ?? [])
    return isCurrent ? mergeExchanges(earlier, current.exchanges) : earlier
  }, [saved.data, isCurrent, current.exchanges])
  const isEmpty = exchanges.length === 0
  const latest = exchanges.at(-1)
  const latestId = latest?.id
  const bottom = useFollowBottom(latestId, latest)

  const cite = useCallback(
    (exchangeId: string, number: number) => {
      setSelection({ exchangeId, number, latestId })
      setIsColumnClosed(false)
    },
    [latestId],
  )

  // After "Show earlier questions", the one that was on top must not move away.
  const list = useRef<HTMLOListElement>(null)
  const onTop = useRef<Element | null>(null)
  const oldestId = exchanges[0]?.id
  useLayoutEffect(() => {
    onTop.current?.scrollIntoView({ block: 'start' })
    onTop.current = null
  }, [oldestId])

  // A new question ends the look at an old answer, so that its own sources can appear.
  const selected =
    selection?.latestId === latestId
      ? exchanges.find(({ id }) => id === selection?.exchangeId)
      : undefined
  const answered = exchanges.filter(({ result }) => result && !result.refused)
  const shown = selected ?? answered.at(-1)
  // What the server said when the chat was loaded, and what was deleted in this tab since.
  const deletedBefore = shown?.result?.deletedDocuments
  const deleted = useMemo(
    () => new Set([...(deletedBefore ?? []), ...deletedHere]),
    [deletedBefore, deletedHere],
  )
  const panel = {
    sources: shown?.result?.sources ?? [],
    deleted,
    highlighted: selected ? (selection?.number ?? null) : null,
    // With a single answer, it is clear where the sources belong.
    question: answered.length > 1 ? shown?.question : undefined,
  }

  const first = exchanges.find(({ status }) => status === 'done') ?? exchanges[0]
  // As the server makes it: without line breaks.
  const title = saved.data?.pages[0]?.title ?? first?.question.replace(/\s+/g, ' ')
  usePageTitle(title ? shorten(title, 60) : 'Chat')
  const user = auth.status === 'signed_in' ? auth.user : null

  return (
    <>
      <PageCard>
        <PageTitle icon={<ChatIcon width={26} height={26} />}>
          {title ?? (chatId ? 'Chat' : 'New Chat')}
        </PageTitle>
        {/* tabIndex: without it, the keyboard could not scroll a long answer. */}
        <div
          tabIndex={isEmpty ? undefined : 0}
          role="region"
          aria-label="Conversation"
          className="relative -mx-1 flex min-h-0 flex-1 flex-col overflow-y-auto px-1"
        >
          {saved.hasNextPage && (
            <div className="flex flex-col items-center gap-3 pt-[22px]">
              {saved.isFetchNextPageError && (
                <Alert kind="error">The earlier questions could not be loaded.</Alert>
              )}
              <Button
                variant="outline"
                size="medium"
                aria-disabled={saved.isFetchingNextPage}
                onClick={() => {
                  if (saved.isFetchingNextPage) return
                  onTop.current = list.current?.firstElementChild ?? null
                  void saved.fetchNextPage()
                }}
              >
                {saved.isFetchingNextPage ? 'Loading…' : 'Show earlier questions'}
              </Button>
            </div>
          )}
          {!isEmpty && (
            <ol ref={list} className="flex flex-col gap-6 py-[22px]">
              {exchanges.map((exchange) => (
                <ExchangeView
                  key={exchange.id}
                  exchange={exchange}
                  initials={getInitials(user?.full_name ?? user?.email ?? '')}
                  onCite={cite}
                />
              ))}
            </ol>
          )}
          {isEmpty && saved.isLoading && (
            <p role="status" className="text-muted-foreground py-[22px]">
              Loading the chat…
            </p>
          )}
          {isEmpty && saved.isLoadingError && (
            <LoadingProblem error={saved.error} onRetry={() => void saved.refetch()} />
          )}
          {isEmpty && !chatId && <Welcome />}
          {/* On phones, the input covers the end of the page. The margin scrolls past it. */}
          <div ref={bottom} className="h-px shrink-0 max-md:scroll-mb-96" />
        </div>
        <p role="status" className="sr-only">
          {describeProgress(latest)}
        </p>
        <div className="bg-card sticky bottom-0 flex shrink-0 flex-col gap-3 pt-2 pb-4">
          <UploadList />
          {isDraggingFiles && (
            <p className="bg-secondary rounded-xl border border-dashed py-3 text-center font-semibold">
              Drop your files now
            </p>
          )}
          {/* A chat that could not be loaded may not exist, so there is nothing to ask. */}
          {!(isEmpty && saved.isLoadingError) && <Composer chatId={chatId} isCurrent={isCurrent} />}
        </div>
      </PageCard>
      {isWide && panel.sources.length > 0 && !isColumnClosed && (
        <SourcesColumn
          {...panel}
          onClose={() => {
            setIsColumnClosed(true)
            setSelection(null)
          }}
        />
      )}
      {!isWide && selected && <SourcesDialog {...panel} onClose={() => setSelection(null)} />}
    </>
  )
}
