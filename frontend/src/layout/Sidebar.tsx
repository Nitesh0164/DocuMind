import { startTransition, useState, type ReactNode } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router'
import {
  ChartIcon,
  ChatIcon,
  ChevronDownIcon,
  ClockIcon,
  FileIcon,
  LayersIcon,
  PlusIcon,
  UploadIcon,
} from '@/components/icons'
import { Button } from '@/components/ui/button'
import { DEMO_HINT, useAuth } from '@/features/auth/auth-context'
import { useChat } from '@/features/chat/chat-context'
import { useChats } from '@/features/chat/useChats'
import { TYPE_LABELS } from '@/features/documents/document-types'
import { DocumentStatusLabel } from '@/features/documents/DocumentStatusLabel'
import { useUploads } from '@/features/documents/upload-context'
import { useDocuments } from '@/features/documents/useDocuments'
import { markScrolling } from '@/lib/scrolling'
import { cn } from '@/lib/utils'

// The sidebar is as high as the window. Everything in it keeps its height, except the list
// of chats: it takes all the room that is left, down to the bottom, and scrolls inside. So
// the headings and the last link stay where they are.
//
// My Documents shows three rows. The others are reached by scrolling inside its list.
const SHOWN_DOCUMENTS = 3
// A list that scrolls. "*:shrink-0" is needed: a flex box that is too low first makes its
// rows lower, and only scrolls when they cannot shrink any more. Then five thin rows were
// seen and not whole ones.
const LIST = 'scrollbar-slim flex flex-col gap-1 overflow-y-auto *:shrink-0'
// A document row is 56 px high (h-14), and between two rows are 4 px. So three are 176 px.
const DOCUMENTS_LIST = cn(LIST, 'max-h-[176px]')
// "flex-1" takes the room that is left. A small least height allows the list to be lower
// than its rows: without one a flex item is at least as high as its content, and would grow
// and not scroll. The usual value is 0. Here it is two chat rows (2 x 37 px and 4 px between
// them), and it only matters in a window that is too low for the sidebar: there the list
// would get no height at all. With it, the sidebar as a whole scrolls then.
const CHATS_LIST = cn(LIST, 'min-h-[78px] flex-1')
const ROW = 'hover:bg-secondary flex w-full items-center gap-3 rounded-xl px-3.5 text-left'
const NAVIGATION_ROW = cn(ROW, 'h-[42px] text-base')
const CHAT_ROW = 'hover:bg-secondary block truncate rounded-xl py-[9px] pr-3.5 pl-11 text-[15px]'

const LINKS = [
  { to: '/', label: 'Chat', Icon: ChatIcon },
  { to: '/documents', label: 'Documents', Icon: LayersIcon },
]
// Only admins see this one. The server checks the role again at every request.
const ADMIN_LINK = { to: '/admin', label: 'Admin', Icon: ChartIcon }

interface SectionProps {
  title: string
  icon?: ReactNode
  className?: string
  children: ReactNode
}

interface MoreProps {
  query: {
    hasNextPage: boolean
    isFetchingNextPage: boolean
    isFetchNextPageError: boolean
    fetchNextPage: () => unknown
  }
  /** For example "chats": "Load more chats". The pages have buttons of their own. */
  what: string
  className: string
}

/**
 * The last row of a list of which the server has more. The lists come in pages of 20, so
 * without it the rest could only be reached on the page with all of them.
 */
function LoadMoreRow({ query, what, className }: MoreProps) {
  const { isFetchingNextPage } = query
  if (!query.hasNextPage) return null
  let label = `Load more ${what}`
  if (isFetchingNextPage) label = 'Loading…'
  else if (query.isFetchNextPageError) label = 'Not loaded. Try again'
  return (
    <li>
      <button
        type="button"
        aria-disabled={isFetchingNextPage}
        onClick={() => {
          if (!isFetchingNextPage) void query.fetchNextPage()
        }}
        className={cn(
          className,
          'text-muted-foreground w-full text-left leading-[19px] font-medium',
        )}
      >
        {label}
      </button>
    </li>
  )
}

/** A heading that opens and closes the list below it. */
function Section({ title, icon, className, children }: SectionProps) {
  const [isOpen, setIsOpen] = useState(true)
  return (
    <section className={cn('flex flex-col gap-1', className)}>
      <h2>
        <button
          type="button"
          aria-expanded={isOpen}
          onClick={() => setIsOpen(!isOpen)}
          className="flex h-[30px] w-full items-center gap-2.5 rounded-xl px-3.5 pb-0.5 text-base font-bold"
        >
          {icon}
          <span className="flex-1 text-left">{title}</span>
          <ChevronDownIcon width={18} height={18} className={isOpen ? 'rotate-180' : undefined} />
        </button>
      </h2>
      {isOpen && children}
    </section>
  )
}

function MyDocuments({ onNavigate }: { onNavigate?: () => void }) {
  const { documents, total, query } = useDocuments()
  const { error } = query
  let note: string | undefined
  if (error && !documents) note = 'Your documents could not be loaded.'
  else if (!documents) note = 'Loading…'
  else if (documents.length === 0) note = 'No documents yet.'

  return (
    <Section title={total === undefined ? 'My Documents' : `My Documents (${total})`}>
      {note && <p className="text-muted-foreground px-3.5 py-2 text-[15px]">{note}</p>}
      {/* Its rows cannot be focused. So the list itself can, if it scrolls: then the arrow
          keys move it. */}
      <ul
        aria-label="My documents"
        tabIndex={documents && documents.length > SHOWN_DOCUMENTS ? 0 : undefined}
        onScroll={markScrolling}
        className={DOCUMENTS_LIST}
      >
        {documents?.map((document) => (
          <li key={document.id} className="flex h-14 items-center gap-3 px-3.5">
            <FileIcon label={TYPE_LABELS[document.type]} className="shrink-0" />
            <div className="min-w-0 leading-tight">
              <p className="truncate text-[15px] font-medium" title={document.filename}>
                {document.filename}
              </p>
              <DocumentStatusLabel document={document} />
            </div>
          </li>
        ))}
        <LoadMoreRow
          query={query}
          what="documents"
          className="hover:bg-secondary rounded-xl py-[9px] pr-3.5 pl-[52px] text-[15px]"
        />
      </ul>
      {total !== undefined && total > SHOWN_DOCUMENTS && (
        <NavLink
          to="/documents"
          onClick={onNavigate}
          className="hover:bg-secondary rounded-xl py-[9px] pr-3.5 pl-[52px] text-[15px] font-semibold"
        >
          See all documents →
        </NavLink>
      )}
    </Section>
  )
}

function ChatHistory({ onNavigate }: { onNavigate?: () => void }) {
  const query = useChats()
  const { data, error, hasNextPage } = query
  const chats = data?.pages.flatMap(({ items }) => items)
  let note: string | undefined
  if (error && !chats) note = 'Your chats could not be loaded.'
  else if (!chats) note = 'Loading…'
  else if (chats.length === 0) note = 'No chats yet.'

  return (
    // The same two classes as on the list: every box between the sidebar and the list must
    // pass the limited height on, or the list never learns how much room there is.
    <Section title="Chat History" icon={<ClockIcon />} className="min-h-0 flex-1">
      {note && <p className="text-muted-foreground py-2 pr-3.5 pl-11 text-[15px]">{note}</p>}
      <ul aria-label="Chat history" onScroll={markScrolling} className={CHATS_LIST}>
        {chats?.map(({ id, title }) => (
          <li key={id}>
            <NavLink
              to={`/chats/${id}`}
              title={title}
              onClick={onNavigate}
              className={({ isActive }) =>
                cn(CHAT_ROW, 'leading-[19px]', isActive && 'bg-secondary font-medium')
              }
            >
              {title}
            </NavLink>
          </li>
        ))}
        <LoadMoreRow query={query} what="chats" className={CHAT_ROW} />
      </ul>
      {chats && (chats.length > 0 || hasNextPage) && (
        // The last row of the sidebar. It stays at the bottom, below the list.
        // "shrink-0": a row that cuts its text ("truncate") may also be made lower by a flex
        // box. Then half of this link was cut off.
        <NavLink
          to="/chats"
          end
          onClick={onNavigate}
          className={cn(CHAT_ROW, 'shrink-0 font-semibold')}
        >
          See all chats →
        </NavLink>
      )}
    </Section>
  )
}

/** `onNavigate` closes the menu on small screens. */
export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { canUpload, openFilePicker } = useUploads()
  const { isAnswering, startNew } = useChat()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const auth = useAuth()
  const isAdmin = auth.status === 'signed_in' && auth.user.role === 'admin'
  const links = isAdmin ? [...LINKS, ADMIN_LINK] : LINKS
  return (
    <nav aria-label="Main" className="flex min-h-0 flex-1 flex-col gap-1 px-1.5 py-2">
      {/* All that keeps its height. Only the chats below give way. */}
      <div className="flex shrink-0 flex-col gap-1">
        <Button
          aria-disabled={isAnswering}
          title={isAnswering ? 'Wait for the answer, or stop it first' : undefined}
          onClick={() => {
            if (isAnswering) return
            // The router changes the page in a transition. In the same one, the old chat and the
            // new address are never mixed.
            startTransition(startNew)
            void navigate('/')
            onNavigate?.()
          }}
          className="mb-3.5 justify-start"
        >
          <PlusIcon />
          New Chat
        </Button>
        {links.map(({ to, label, Icon }) => (
          <NavLink
            key={to}
            to={to}
            end
            onClick={onNavigate}
            className={cn(
              NAVIGATION_ROW,
              (pathname === to || (to === '/' && pathname.startsWith('/chats'))) &&
                'bg-secondary font-semibold',
            )}
          >
            <Icon />
            {label}
          </NavLink>
        ))}
        <button
          type="button"
          aria-disabled={!canUpload}
          title={canUpload ? undefined : DEMO_HINT}
          onClick={() => {
            if (!canUpload) return
            openFilePicker()
            onNavigate?.()
          }}
          className={cn(NAVIGATION_ROW, 'aria-disabled:cursor-default aria-disabled:opacity-60')}
        >
          <UploadIcon />
          Upload Documents
        </button>
        <div className="mx-1 my-3 border-t" />
        <MyDocuments onNavigate={onNavigate} />
        <div className="mx-1 my-3 border-t" />
      </div>
      <ChatHistory onNavigate={onNavigate} />
    </nav>
  )
}
