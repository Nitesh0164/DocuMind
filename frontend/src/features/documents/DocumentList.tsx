import type { UserDocument } from '@/api/types'
import { FileIcon } from '@/components/icons'
import { formatDateTime, formatFileSize } from '@/lib/format'
import { TYPE_LABELS } from './document-types.ts'
import { DocumentStatusLabel } from './DocumentStatusLabel.tsx'

export function DocumentList({ documents }: { documents: UserDocument[] }) {
  return (
    <ul aria-label="Your documents" className="flex flex-col gap-2">
      {documents.map((document) => (
        <li key={document.id} className="flex items-center gap-3.5 rounded-2xl border px-4 py-3.5">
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
        </li>
      ))}
    </ul>
  )
}
