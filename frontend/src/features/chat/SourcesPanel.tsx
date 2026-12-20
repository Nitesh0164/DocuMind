import { Dialog } from 'radix-ui'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { AnySource, ChatSource, WebSource } from '@/api/types'
import { BookIcon, CloseIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { Thumbnail } from '@/features/documents/Thumbnail'
import { VideoPlayer } from '@/features/documents/VideoPlayer'
import { cn } from '@/lib/utils'
import { formatTimeRange, getSourceName, getWebLink } from './sources.ts'

interface SourceListProps {
  sources: AnySource[]
  /** The IDs of the documents that the user has deleted since the answer was written. */
  deleted: ReadonlySet<string>
  /** The number of the citation that was clicked. */
  highlighted: number | null
  /** The question whose answer has these sources, if the chat has several. */
  question?: string
}

interface SourcesPanelProps extends SourceListProps {
  onClose: () => void
}

const PLACE = 'text-muted-foreground mt-0.5 text-[13px]'
export const DELETED_NOTE = 'This document was deleted.'

/**
 * Where a web source leads. The only link on the page that goes to another website.
 *
 * - The address was checked: see getWebLink(). Without a good one, there is no link.
 * - It opens in a new tab, and "noopener" keeps that page from reaching back into ours.
 * - "noreferrer" and the policy keep it from learning that the visitor comes from here.
 * - The site is always shown, because a title can claim to be anything.
 */
function WebPlace({ source }: { source: WebSource }) {
  const link = getWebLink(source)
  return (
    <>
      <p className={PLACE}>Web page{link && ` · ${link.hostname}`}</p>
      <p className={PLACE}>From the public web, not from your documents.</p>
      {link && (
        <a
          href={link.href}
          target="_blank"
          rel="noopener noreferrer nofollow"
          referrerPolicy="no-referrer"
          className="mt-1.5 inline-block text-[13px] font-semibold underline underline-offset-2"
        >
          Open the page in a new tab
        </a>
      )}
    </>
  )
}

interface SourceCardProps {
  source: AnySource
  isHighlighted: boolean
  /** True if the document is gone. The source stays, as a record of what the answer used. */
  isDeleted: boolean
}

function SourceCard({ source, isHighlighted, isDeleted }: SourceCardProps) {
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
        <p className="text-[15px] font-semibold break-words">{getSourceName(source)}</p>
        {source.kind === 'web' ? (
          <WebPlace source={source} />
        ) : source.kind === 'summary' ? (
          <p className={PLACE}>Summary of this document</p>
        ) : (
          <PassagePlace source={source} isDeleted={isDeleted} />
        )}
        {isDeleted && <p className="mt-1.5 text-[13px] font-semibold">{DELETED_NOTE}</p>}
      </div>
    </li>
  )
}

/**
 * The page or the moment of a passage, with the video or the image if there is one.
 * Of a deleted document, the server gives neither. So they are not even asked for.
 */
function PassagePlace({ source, isDeleted }: { source: ChatSource; isDeleted: boolean }) {
  return (
    <>
      {source.page !== null && (
        <p className="text-muted-foreground mt-0.5 text-[13px]">Page {source.page}</p>
      )}
      {source.type === 'video' && source.start_seconds !== null && (
        <>
          <p className="text-muted-foreground mt-0.5 mb-2.5 text-[13px]">
            {formatTimeRange(source)}
          </p>
          {!isDeleted && (
            <VideoPlayer
              documentId={source.document_id}
              filename={source.filename}
              start={source.start_seconds}
            />
          )}
        </>
      )}
      {source.type === 'image' && !isDeleted && (
        <div className="mt-2.5">
          <Thumbnail documentId={source.document_id} filename={source.filename} />
        </div>
      )}
    </>
  )
}

function SourceList({ sources, deleted, highlighted, question }: SourceListProps) {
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
            isDeleted={source.kind !== 'web' && deleted.has(source.document_id)}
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
