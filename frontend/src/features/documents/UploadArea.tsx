import { CloseIcon, FileIcon, UploadIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { MAX_UPLOAD_MB } from './file-check.ts'
import { useUploads, type Upload } from './upload-context.ts'

const STATUS_TEXTS = { waiting: 'Waiting for its turn…', uploading: 'Uploading…' }

function UploadRow({ upload, onDismiss }: { upload: Upload; onDismiss: () => void }) {
  const isRunning = upload.status === 'waiting' || upload.status === 'uploading'
  return (
    <li className="bg-muted flex items-center gap-3 rounded-xl px-3.5 py-2.5">
      <FileIcon className="shrink-0" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-medium">{upload.filename}</p>
        <p
          className={cn(
            'mt-0.5 text-[13px] break-words',
            upload.status === 'failed' ? 'text-destructive font-medium' : 'text-muted-foreground',
          )}
        >
          {isRunning ? STATUS_TEXTS[upload.status as keyof typeof STATUS_TEXTS] : upload.message}
        </p>
      </div>
      {!isRunning && (
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Remove the message about ${upload.filename}`}
          onClick={onDismiss}
        >
          <CloseIcon width={18} height={18} />
        </Button>
      )}
    </li>
  )
}

/** Running uploads, and those that need the attention of the user. */
export function UploadList() {
  const { uploads, announcement, dismiss } = useUploads()
  return (
    <>
      {uploads.length > 0 && (
        <ul aria-label="Running uploads and problems" className="flex flex-col gap-2">
          {uploads.map((upload) => (
            <UploadRow key={upload.id} upload={upload} onDismiss={() => dismiss(upload.id)} />
          ))}
        </ul>
      )}
      <p role="status" className="sr-only">
        {announcement}
      </p>
    </>
  )
}

/** Files can be dropped anywhere on the page. This is the place that says so. */
export function UploadArea() {
  const { isDraggingFiles, openFilePicker } = useUploads()
  return (
    <section aria-label="Upload" className="flex flex-col gap-3">
      <div
        className={cn(
          'flex flex-col items-center gap-3 rounded-2xl border border-dashed px-5 py-8 text-center',
          isDraggingFiles ? 'border-foreground bg-secondary' : 'border-input',
        )}
      >
        <UploadIcon width={26} height={26} />
        <div>
          <p className="font-semibold">
            {isDraggingFiles ? 'Drop your files now' : 'Choose files or drop them here'}
          </p>
          <p className="text-muted-foreground mt-1 text-sm">
            PDF, PNG, JPG or MP4, up to {MAX_UPLOAD_MB} MB each. Videos up to 3 minutes.
          </p>
        </div>
        <Button variant="outline" size="medium" onClick={openFilePicker}>
          Choose files
        </Button>
      </div>
      <UploadList />
    </section>
  )
}
