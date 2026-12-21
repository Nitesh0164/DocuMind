import { useRef, useState } from 'react'
import type { UserDocument } from '@/api/types'
import { FileIcon, TrashIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { DEMO_HINT, useIsDemo } from '@/features/auth/auth-context'
import { formatDateTime, formatFileSize } from '@/lib/format'
import { DeleteDocumentDialog } from './DeleteDocumentDialog.tsx'
import { TYPE_LABELS } from './document-types.ts'
import { DocumentStatusLabel } from './DocumentStatusLabel.tsx'

/** The rows of the Documents page. It stays on the page when the last row is deleted, so
 * that it can still say what happened. */
export function DocumentList({ documents }: { documents: UserDocument[] }) {
  // The document that the dialog asks about. Only one dialog can be open.
  const [asked, setAsked] = useState<UserDocument | null>(null)
  const [announcement, setAnnouncement] = useState('')
  const list = useRef<HTMLUListElement>(null)
  const isDemo = useIsDemo()

  return (
    <>
      {documents.length === 0 && (
        <div className="py-6 text-center">
          <h2 className="font-semibold">You have no documents yet</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            {isDemo
              ? 'The owner of this demo has not added any yet.'
              : 'Upload your first file. Its status changes to “Ready” when it has been read.'}
          </p>
        </div>
      )}
      {/* tabIndex -1: it can take the focus when a row was deleted, but Tab skips it. */}
      <ul
        ref={list}
        tabIndex={-1}
        aria-label="Your documents"
        hidden={documents.length === 0}
        className="flex flex-col gap-2 outline-none"
      >
        {documents.map((document) => (
          <li
            key={document.id}
            className="flex items-center gap-3.5 rounded-2xl border px-4 py-3.5"
          >
            <FileIcon label={TYPE_LABELS[document.type]} className="shrink-0" />
            {/* On phones, the status is below the text. */}
            <div className="min-w-0 flex-1 sm:flex sm:items-center sm:gap-4">
              <div className="min-w-0 flex-1">
                <p className="truncate text-[15px] font-medium" title={document.filename}>
                  {document.filename}
                </p>
                <p className="text-muted-foreground mt-0.5 text-[13px]">
                  {formatFileSize(document.size_bytes)} · {formatDateTime(document.created_at)}
                </p>
                {document.error_message && (
                  <p className="text-destructive mt-1 text-[13px]">{document.error_message}</p>
                )}
              </div>
              <DocumentStatusLabel document={document} />
            </div>
            <Button
              variant="ghost"
              size="icon"
              aria-label={`Delete ${document.filename}`}
              // Greyed out and still reachable by keyboard, so that the reason can be read.
              aria-disabled={isDemo}
              title={isDemo ? DEMO_HINT : 'Delete'}
              onClick={() => {
                if (!isDemo) setAsked(document)
              }}
              className="text-muted-foreground hover:text-destructive shrink-0"
            >
              <TrashIcon />
            </Button>
          </li>
        ))}
      </ul>
      {/* Screen readers read this out. Sighted users see the row disappear. */}
      <p role="status" className="sr-only">
        {announcement}
      </p>
      {asked && (
        <DeleteDocumentDialog
          document={asked}
          focusAfterwards={list}
          onClose={(wasDeleted) => {
            setAsked(null)
            if (wasDeleted) setAnnouncement(`${asked.filename} was deleted.`)
          }}
        />
      )}
    </>
  )
}
