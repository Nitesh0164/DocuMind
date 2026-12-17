import type { ReactNode } from 'react'
import { Logo } from '@/components/Logo'

interface AuthLayoutProps {
  children: ReactNode
  /** The grey half. Small screens leave it out, because it only introduces the product. */
  panel: ReactNode
}

/** Two equal halves from 1072 px, like in the design: 2 x 520 px and the margin of the panel. */
export function AuthLayout({ children, panel }: AuthLayoutProps) {
  return (
    // min-h and not h: on a small or zoomed screen, the page can scroll.
    <div className="flex min-h-dvh">
      <div className="flex min-w-0 flex-[1_1_520px] flex-col px-5 py-6 sm:px-14 sm:py-10">
        <Logo small />
        <main className="flex flex-1 items-center justify-center py-8">{children}</main>
        <footer className="text-muted-foreground text-[13px]">
          © {new Date().getFullYear()} DocuMind
        </footer>
      </div>
      <aside className="bg-muted border-panel m-4 hidden flex-[1_1_520px] flex-col justify-center rounded-3xl border p-14 min-[1072px]:flex">
        {panel}
      </aside>
    </div>
  )
}
