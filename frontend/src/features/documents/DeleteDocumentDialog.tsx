import { AlertDialog } from 'radix-ui'
import { useState, type RefObject } from 'react'
import type { UserDocument } from '@/api/types'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { useDeleteDocument } from './useDocuments.ts'

interface DeleteDocumentDialogProps {
  document: UserDocument
  /** `wasDeleted` is false if the user changed their mind. */
  onClose: (wasDeleted: boolean) => void
  /** Gets the focus if the button that opened the dialog is gone, with its row. */
  focusAfterwards: RefObject<HTMLElement | null>
}

/**
 * Asks before a document is deleted, because it cannot be brought back.
 *
 * An "alert dialog" is a dialog that needs an answer: a click next to it or on the page
 * behind it does nothing. The focus starts on "Cancel", so that Enter on a key that was
 * hit by mistake deletes nothing.
 */
export function DeleteDocumentDialog({
  document,
  onClose,
  focusAfterwards,
}: DeleteDocumentDialogProps) {
  const deletion = useDeleteDocument()
  // The button that opened it. Radix gives the focus back only to its own trigger button.
  const [opener] = useState(() => window.document.activeElement)

  function confirm(): void {
    if (deletion.isPending) return // a second click must not send a second request
    deletion.mutate(document, { onSuccess: () => onClose(true) })
  }

  return (
    <AlertDialog.Root
      open
      onOpenChange={(isOpen) => {
        // Escape while the request runs: the document may be deleted already. Wait for it.
        if (!isOpen && !deletion.isPending) onClose(false)
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="fixed inset-0 bg-black/40" />
        <AlertDialog.Content
          onCloseAutoFocus={(event) => {
            // Without this, the focus would fall back to the top of the page, and a
            // keyboard user would have to find the list again.
            event.preventDefault()
            const isThere = opener instanceof HTMLElement && opener.isConnected
            ;(isThere ? opener : focusAfterwards.current)?.focus()
          }}
          className="bg-card fixed top-1/2 left-1/2 flex max-h-[90dvh] w-[min(460px,calc(100vw-32px))] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-[20px] p-6"
        >
          <AlertDialog.Title className="text-xl font-semibold">
            Delete this document?
          </AlertDialog.Title>
          <p
            dir="auto"
            className="bg-secondary rounded-xl px-4 py-3 text-[15px] font-medium break-words"
          >
            {document.filename}
          </p>
          <AlertDialog.Description className="text-muted-foreground text-[15px] leading-normal">
            It disappears from your documents at once, and new answers will not use it. Earlier
            answers stay as they are, and show it as a deleted source. This cannot be undone.
          </AlertDialog.Description>
          {deletion.error && (
            <Alert kind="error">The document was not deleted. {deletion.error.message}</Alert>
          )}
          <div className="flex flex-wrap justify-end gap-3">
            <AlertDialog.Cancel asChild>
              <Button variant="outline" size="medium" aria-disabled={deletion.isPending}>
                Cancel
              </Button>
            </AlertDialog.Cancel>
            {/* Not AlertDialog.Action: that closes the dialog before the server has answered. */}
            <Button
              size="medium"
              aria-disabled={deletion.isPending}
              onClick={confirm}
              className="bg-destructive hover:bg-destructive/90 text-white"
            >
              {deletion.isPending ? 'Deleting…' : deletion.error ? 'Try again' : 'Delete'}
            </Button>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  )
}
