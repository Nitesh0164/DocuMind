import type { ReactNode } from 'react'
import { Logo } from '@/components/Logo'

interface AuthLayoutProps {
  title: string
  children: ReactNode
  footer: ReactNode
}

/** The card in the middle of the login and the registration page. */
export function AuthLayout({ title, children, footer }: AuthLayoutProps) {
  return (
    // min-h and not h: on a small or zoomed screen, the page can scroll.
    <main className="flex min-h-dvh flex-col items-center justify-center gap-6 px-4 py-8">
      <div className="flex flex-col items-center gap-2 text-center">
        <Logo />
        <p className="text-muted-foreground text-[15px]">Your AI Document Research Assistant</p>
      </div>
      <div className="bg-card flex w-full max-w-[420px] flex-col gap-5 rounded-[20px] border p-5 sm:p-7">
        <h1 className="text-[22px] font-semibold">{title}</h1>
        {children}
      </div>
      <p className="text-[15px]">{footer}</p>
    </main>
  )
}
