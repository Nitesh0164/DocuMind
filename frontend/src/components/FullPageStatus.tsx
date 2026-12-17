import type { ReactNode } from 'react'

/** For the moments in which there is no page to show yet. */
export function FullPageStatus({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 p-6 text-center">
      {children}
    </main>
  )
}
