import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** The white card with the content of a page. */
export function PageCard({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <main
      className={cn(
        'bg-card flex min-w-0 flex-1 flex-col rounded-[20px] border px-4 pt-5 sm:px-7',
        className,
      )}
    >
      {children}
    </main>
  )
}

export function PageTitle({ icon, children }: { icon: ReactNode; children: string }) {
  return (
    <div className="flex shrink-0 items-center gap-3.5 border-b pb-4 [&>svg]:shrink-0">
      {icon}
      <h1 title={children} className="min-w-0 truncate text-[22px] leading-10 font-semibold">
        {children}
      </h1>
    </div>
  )
}
