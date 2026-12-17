import { useCallback, useState } from 'react'
import { ChatIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/features/auth/auth-context'
import { UploadList } from '@/features/documents/UploadArea'
import { useUploads } from '@/features/documents/upload-context'
import { useDocuments } from '@/features/documents/useDocuments'
import { PageCard, PageTitle } from '@/layout/PageCard'
import { getInitials } from '@/lib/initials'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { usePageTitle } from '@/lib/usePageTitle'
import { useChat, type Exchange } from './chat-context.ts'
import { Composer } from './Composer.tsx'
import { ExchangeView } from './ExchangeView.tsx'
import { SourcesColumn, SourcesDialog } from './SourcesPanel.tsx'
import { useFollowBottom } from './useFollowBottom.ts'

function Welcome() {
  const { data: documents } = useDocuments()
  const { openFilePicker } = useUploads()
  const hasNone = documents?.length === 0
  return (
    <div className="m-auto flex flex-col items-center gap-3 py-8 text-center">
      <h2 className="text-xl font-semibold">
        {hasNone ? 'Upload your first PDF' : 'What do you want to know?'}
      </h2>
      <p className="text-muted-foreground max-w-md">
        {hasNone
          ? 'Then ask questions about it. The answers name the pages they come from.'
          : 'Ask a question about your documents. The answers name the pages they come from.'}
      </p>
      {hasNone && (
        <Button variant="outline" size="medium" onClick={openFilePicker}>
          Choose files
        </Button>
      )}
    </div>
  )
}

/** Tells screen readers about the answer once, and not again with each piece of text. */
function describeProgress(exchange: Exchange | undefined): string {
  if (exchange?.status === 'running') return 'Searching your documents.'
  if (exchange?.status === 'done') return 'The answer is complete.'
  if (exchange?.status === 'stopped') return 'The answer was stopped.'
  return ''
}

/** The citation that was clicked. */
interface Selection {
  exchangeId: number
  number: number
  /** The newest exchange at that moment. */
  latestId: number | undefined
}

export function ChatPage() {
  usePageTitle('Chat')
  const auth = useAuth()
  const { exchanges, conversation } = useChat()
  const { isDraggingFiles } = useUploads()
  const [selection, setSelection] = useState<Selection | null>(null)
  const [isColumnClosed, setIsColumnClosed] = useState(false)
  const isWide = useMediaQuery('(min-width: 1204px)') // three columns, as in the design
  const latest = exchanges.at(-1)
  const latestId = latest?.id
  const bottom = useFollowBottom(latestId, latest)

  const cite = useCallback(
    (exchangeId: number, number: number) => {
      setSelection({ exchangeId, number, latestId })
      setIsColumnClosed(false)
    },
    [latestId],
  )

  // A new question ends the look at an old answer, so that its own sources can appear.
  const selected =
    selection?.latestId === latestId
      ? exchanges.find(({ id }) => id === selection?.exchangeId)
      : undefined
  const shown = selected ?? exchanges.findLast(({ result }) => result && !result.refused)
  const panel = {
    sources: shown?.result?.sources ?? [],
    highlighted: selected ? (selection?.number ?? null) : null,
  }

  const titled = exchanges.find(({ status }) => status === 'done') ?? exchanges[0]
  const user = auth.status === 'signed_in' ? auth.user : null

  return (
    <>
      <PageCard>
        <PageTitle icon={<ChatIcon width={26} height={26} />}>
          {titled?.question ?? 'New Chat'}
        </PageTitle>
        {/* tabIndex: without it, the keyboard could not scroll a long answer. */}
        <div
          tabIndex={exchanges.length > 0 ? 0 : undefined}
          role="region"
          aria-label="Conversation"
          className="-mx-1 flex min-h-0 flex-1 flex-col overflow-y-auto px-1"
        >
          {exchanges.length === 0 ? (
            <Welcome />
          ) : (
            <ol className="flex flex-col gap-6 py-[22px]">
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
              Drop your PDF files now
            </p>
          )}
          <Composer key={conversation} autoFocus={conversation > 1} />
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
