import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/**
 * The white card with the content of a page.
 *
 * "relative" keeps the hidden texts for screen readers inside. They are positioned, so
 * otherwise they would make the whole page longer than the window.
 */
export function PageCard({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <main
      className={cn(
        'bg-card relative flex min-w-0 flex-1 flex-col rounded-[20px] border px-4 pt-5 sm:px-7',
        className,
      )}
    >
      {children}
    </main>
  )
}

export function PageTitle({ icon, children }: { icon: ReactNode; children: string }) {
  return (
    <div className="flex shrink-0 items-center gap-3.5 border-b pb-4 max-md:pt-1.5 max-md:pb-[22px] [&>svg]:shrink-0">
      {icon}
      {/* Phones have little room in a line, so a long title gets two. */}
      <h1
        dir="auto"
        title={children}
        className="line-clamp-2 min-w-0 text-[22px] leading-7 font-semibold break-words md:block md:truncate md:leading-10"
      >
        {children}
      </h1>
    </div>
  )
}
