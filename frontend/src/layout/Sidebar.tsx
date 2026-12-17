import { useState, type ReactNode } from 'react'
import { NavLink, useNavigate } from 'react-router'
import {
  ChatIcon,
  ChevronDownIcon,
  FileIcon,
  LayersIcon,
  PlusIcon,
  UploadIcon,
} from '@/components/icons'
import { Button } from '@/components/ui/button'
import { useChat } from '@/features/chat/chat-context'
import { TYPE_LABELS } from '@/features/documents/document-types'
import { DocumentStatusLabel } from '@/features/documents/DocumentStatusLabel'
import { useUploads } from '@/features/documents/upload-context'
import { useDocuments } from '@/features/documents/useDocuments'
import { cn } from '@/lib/utils'

const SHOWN_DOCUMENTS = 5
const ROW = 'hover:bg-secondary flex w-full items-center gap-3 rounded-xl px-3.5 text-left'
const NAVIGATION_ROW = cn(ROW, 'h-[42px] text-base')

const LINKS = [
  { to: '/', label: 'Chat', Icon: ChatIcon },
  { to: '/documents', label: 'Documents', Icon: LayersIcon },
]

/** A heading that opens and closes the list below it. */
function Section({ title, children }: { title: string; children: ReactNode }) {
  const [isOpen, setIsOpen] = useState(true)
  return (
    <section className="flex flex-col gap-1">
      <h2>
        <button
          type="button"
          aria-expanded={isOpen}
          onClick={() => setIsOpen(!isOpen)}
          className="flex h-[30px] w-full items-center justify-between rounded-xl px-3.5 pb-0.5 text-base font-bold"
        >
          {title}
          <ChevronDownIcon width={18} height={18} className={isOpen ? 'rotate-180' : undefined} />
        </button>
      </h2>
      {isOpen && children}
    </section>
  )
}

function MyDocuments({ onNavigate }: { onNavigate?: () => void }) {
  const { data: documents, error } = useDocuments()
  let note: string | undefined
  if (error && !documents) note = 'Your documents could not be loaded.'
  else if (!documents) note = 'Loading…'
  else if (documents.length === 0) note = 'No documents yet.'

  return (
    <Section title={documents ? `My Documents (${documents.length})` : 'My Documents'}>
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
      {documents && documents.length > SHOWN_DOCUMENTS && (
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

/** The chat history follows in Phase 5.2c. `onNavigate` closes the menu on small screens. */
export function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { openFilePicker } = useUploads()
  const { isAnswering, startNew } = useChat()
  const navigate = useNavigate()
  return (
    <nav aria-label="Main" className="flex flex-col gap-1 px-1.5 py-2">
      <Button
        aria-disabled={isAnswering}
        title={isAnswering ? 'Wait for the answer, or stop it first' : undefined}
        onClick={() => {
          if (isAnswering) return
          startNew()
          void navigate('/')
          onNavigate?.()
        }}
        className="mb-3.5 justify-start"
      >
        <PlusIcon />
        New Chat
      </Button>
      {LINKS.map(({ to, label, Icon }) => (
        <NavLink
          key={to}
          to={to}
          end
          onClick={onNavigate}
          className={({ isActive }) => cn(NAVIGATION_ROW, isActive && 'bg-secondary font-semibold')}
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
    </nav>
  )
}
