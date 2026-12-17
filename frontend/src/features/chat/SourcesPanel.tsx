import { Dialog } from 'radix-ui'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { ChatSource } from '@/api/types'
import { BookIcon, CloseIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { Thumbnail } from '@/features/documents/Thumbnail'
import { VideoPlayer } from '@/features/documents/VideoPlayer'
import { cn } from '@/lib/utils'
import { formatTimeRange } from './sources.ts'

interface SourceListProps {
  sources: ChatSource[]
  /** The number of the citation that was clicked. */
  highlighted: number | null
  /** The question whose answer has these sources, if the chat has several. */
  question?: string
}

interface SourcesPanelProps extends SourceListProps {
  onClose: () => void
}

function SourceCard({ source, isHighlighted }: { source: ChatSource; isHighlighted: boolean }) {
  const card = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (isHighlighted) card.current?.scrollIntoView({ block: 'nearest' })
  }, [isHighlighted])

  return (
    <li
      ref={card}
      aria-current={isHighlighted || undefined}
      className={cn(
        'flex items-start gap-2.5 rounded-2xl border px-4 py-3.5',
        isHighlighted && 'border-foreground bg-muted',
      )}
    >
      <span
        aria-hidden="true"
        className="bg-secondary flex size-[30px] shrink-0 items-center justify-center rounded-full font-bold"
      >
        {source.number}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-[15px] font-semibold break-words">{source.filename}</p>
        {source.page !== null && (
          <p className="text-muted-foreground mt-0.5 text-[13px]">Page {source.page}</p>
        )}
        {source.type === 'video' && source.start_seconds !== null && (
          <>
            <p className="text-muted-foreground mt-0.5 mb-2.5 text-[13px]">
              {formatTimeRange(source)}
            </p>
            <VideoPlayer
              documentId={source.document_id}
              filename={source.filename}
              start={source.start_seconds}
            />
          </>
        )}
        {source.type === 'image' && (
          <div className="mt-2.5">
            <Thumbnail documentId={source.document_id} filename={source.filename} />
          </div>
        )}
      </div>
    </li>
  )
}

function SourceList({ sources, highlighted, question }: SourceListProps) {
  return (
    <>
      <p className="bg-secondary flex h-11 shrink-0 items-center justify-center rounded-xl text-[15px] font-semibold">
        Sources ({sources.length})
      </p>
      {question && (
        <p className="text-muted-foreground line-clamp-2 shrink-0 text-[13px] break-words">
          For: <span dir="auto">{question}</span>
        </p>
      )}
      <ol className="flex flex-col gap-3.5">
        {sources.map((source) => (
          <SourceCard
            key={source.number}
            source={source}
            isHighlighted={source.number === highlighted}
          />
        ))}
      </ol>
    </>
  )
}

function PanelHeader({ title, closeButton }: { title: ReactNode; closeButton: ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      <BookIcon width={24} height={24} />
      {title}
      {closeButton}
    </div>
  )
}

const TITLE = 'Sources & Citations'
const TITLE_STYLE = 'flex-1 text-xl font-semibold'
const CLOSE_LABEL = 'Close the sources'

/** The third column of wide screens. */
export function SourcesColumn({ onClose, ...list }: SourcesPanelProps) {
  return (
    <aside
      aria-label={TITLE}
      className="bg-card flex w-80 shrink-0 flex-col gap-3.5 overflow-y-auto rounded-[20px] border p-5 min-[1360px]:w-[362px]"
    >
      <PanelHeader
        title={<h2 className={TITLE_STYLE}>{TITLE}</h2>}
        closeButton={
          <Button
            variant="ghost"
            size="icon"
            aria-label={CLOSE_LABEL}
            onClick={onClose}
            className="size-9"
          >
            <CloseIcon />
          </Button>
        }
      />
      <SourceList {...list} />
    </aside>
  )
}

/** Comes from the right on medium screens, and from below on phones. */
export function SourcesDialog({ onClose, ...list }: SourcesPanelProps) {
  // The citation that opened it. Radix gives the focus back only to its own trigger button.
  const [opener] = useState(() => document.activeElement)
  return (
    <Dialog.Root open onOpenChange={onClose}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-black/40" />
        <Dialog.Content
          aria-describedby={undefined}
          onCloseAutoFocus={() => {
            if (opener instanceof HTMLElement) opener.focus()
          }}
          className="bg-card fixed inset-x-0 bottom-0 flex max-h-[80dvh] flex-col gap-3.5 overflow-y-auto rounded-t-[20px] p-5 md:top-0 md:left-auto md:max-h-none md:w-[400px] md:rounded-none"
        >
          <PanelHeader
            title={<Dialog.Title className={TITLE_STYLE}>{TITLE}</Dialog.Title>}
            closeButton={
              <Dialog.Close asChild>
                <Button variant="ghost" size="icon" aria-label={CLOSE_LABEL}>
                  <CloseIcon />
                </Button>
              </Dialog.Close>
            }
          />
          <SourceList {...list} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
