import type { UserDocument } from '@/api/types'
import { cn } from '@/lib/utils'

type WithStatus = Pick<UserDocument, 'status'>

function describe(document: WithStatus): { dot: string; text: string; className?: string } {
  switch (document.status) {
    case 'ready':
      return { dot: '●', text: 'Ready', className: 'text-success' }
    case 'failed':
      return { dot: '●', text: 'Failed', className: 'text-destructive' }
    case 'processing':
      return { dot: '◌', text: 'Processing…' }
    case 'queued':
      return { dot: '◌', text: 'Waiting…' }
  }
}

/** Needs only the status, so the admin page can show it for documents it knows little about. */
export function DocumentStatusLabel({ document }: { document: WithStatus }) {
  const { dot, text, className } = describe(document)
  return (
    <span className={cn('text-[13px] font-medium', className)}>
      <span aria-hidden="true">{dot} </span>
      {text}
    </span>
  )
}
