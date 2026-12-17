import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

interface AlertProps {
  kind: 'error' | 'info'
  children: ReactNode
}

/** A message that screen readers read out when it appears. */
export function Alert({ kind, children }: AlertProps) {
  return (
    <div
      role={kind === 'error' ? 'alert' : 'status'}
      className={cn(
        'rounded-xl border px-4 py-3 text-[15px] leading-normal',
        kind === 'error' ? 'border-destructive text-destructive' : 'bg-secondary',
      )}
    >
      {children}
    </div>
  )
}
