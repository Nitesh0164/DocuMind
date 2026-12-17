import type { UserDocument } from '@/api/types'
import { cn } from '@/lib/utils'

function describe(document: UserDocument): { dot: string; text: string; className?: string } {
  switch (document.status) {
    case 'ready':
      return { dot: '●', text: 'Ready', className: 'text-success' }
    case 'failed':
      return { dot: '●', text: 'Failed', className: 'text-destructive' }
    case 'processing':
      return { dot: '◌', text: 'Processing…' }
    case 'queued':
      // Images and videos can be uploaded through the API, but nothing processes them yet.
      return document.type === 'pdf'
        ? { dot: '◌', text: 'Waiting…' }
        : { dot: '○', text: 'Not supported yet', className: 'text-muted-foreground' }
  }
}

export function DocumentStatusLabel({ document }: { document: UserDocument }) {
  const { dot, text, className } = describe(document)
  return (
    <span className={cn('text-[13px] font-medium', className)}>
      <span aria-hidden="true">{dot} </span>
      {text}
    </span>
  )
}
