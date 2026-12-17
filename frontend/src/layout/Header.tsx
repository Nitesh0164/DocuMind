import { logOut } from '@/api/session'
import type { User } from '@/api/types'
import { Logo } from '@/components/Logo'
import { Button } from '@/components/ui/button'

export function Header({ user }: { user: User }) {
  return (
    <header className="flex items-center gap-5 px-4 py-4 md:px-7">
      <Logo />
      <span className="text-muted-foreground hidden border-l pl-5 text-[15px] lg:block">
        Your AI Document Research Assistant
      </span>
      <div className="ml-auto flex min-w-0 items-center gap-2.5">
        <span
          aria-hidden="true"
          className="bg-secondary hidden size-[38px] shrink-0 items-center justify-center rounded-full font-bold sm:flex"
        >
          {user.email.charAt(0).toUpperCase()}
        </span>
        <span className="hidden truncate text-[15px] font-semibold sm:block">{user.email}</span>
        <Button variant="outline" size="medium" onClick={logOut}>
          Log out
        </Button>
      </div>
    </header>
  )
}
