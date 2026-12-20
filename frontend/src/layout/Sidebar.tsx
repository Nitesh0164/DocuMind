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
import { useAuth } from '@/features/auth/auth-context'
import { useChat } from '@/features/chat/chat-context'
import { useChats } from '@/features/chat/useChats'
import { TYPE_LABELS } from '@/features/documents/document-types'
import { DocumentStatusLabel } from '@/features/documents/DocumentStatusLabel'
import { useUploads } from '@/features/documents/upload-context'
import { useDocuments } from '@/features/documents/useDocuments'
import { cn } from '@/lib/utils'

const SHOWN_DOCUMENTS = 5
const SHOWN_CHATS = 5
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
  children: ReactNode
}

/** A heading that opens and closes the list below it. */
function Section({ title, icon, children }: SectionProps) {
  const [isOpen, setIsOpen] = useState(true)
  return (
    <section className="flex flex-col gap-1">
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
      <ul className="flex flex-col gap-1">
        {documents?.slice(0, SHOWN_DOCUMENTS).map((document) => (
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
  const { data, error, hasNextPage } = useChats()
  const chats = data?.pages.flatMap(({ items }) => items)
  let note: string | undefined
  if (error && !chats) note = 'Your chats could not be loaded.'
  else if (!chats) note = 'Loading…'
  else if (chats.length === 0) note = 'No chats yet.'

  return (
    <Section title="Chat History" icon={<ClockIcon />}>
      {note && <p className="text-muted-foreground py-2 pr-3.5 pl-11 text-[15px]">{note}</p>}
      <ul className="flex flex-col gap-1">
        {chats?.slice(0, SHOWN_CHATS).map(({ id, title }) => (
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
      </ul>
      {chats && (chats.length > SHOWN_CHATS || hasNextPage) && (
        <NavLink to="/chats" end onClick={onNavigate} className={cn(CHAT_ROW, 'font-semibold')}>
          See all chats →
        </NavLink>
      )}
    </Section>
  )
}

/** `onNavigate` closes the menu on small screens. */
export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { openFilePicker } = useUploads()
  const { isAnswering, startNew } = useChat()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const auth = useAuth()
  const isAdmin = auth.status === 'signed_in' && auth.user.role === 'admin'
  const links = isAdmin ? [...LINKS, ADMIN_LINK] : LINKS
  return (
    <nav aria-label="Main" className="flex flex-col gap-1 px-1.5 py-2">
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
        onClick={() => {
          openFilePicker()
          onNavigate?.()
        }}
        className={NAVIGATION_ROW}
      >
        <UploadIcon />
        Upload Documents
      </button>
      <div className="mx-1 my-3 border-t" />
      <MyDocuments onNavigate={onNavigate} />
      <div className="mx-1 my-3 border-t" />
      <ChatHistory onNavigate={onNavigate} />
    </nav>
  )
}
