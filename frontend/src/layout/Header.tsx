import type { User } from '@/api/types'
import { Logo } from '@/components/Logo'
import { MobileMenu } from './MobileMenu.tsx'
import { UserMenu } from './UserMenu.tsx'

export function Header({ user }: { user: User }) {
  return (
    <header className="flex shrink-0 items-center gap-3 px-4 py-4 md:gap-5 md:px-7">
      <MobileMenu />
      <Logo />
      <span className="text-muted-foreground hidden border-l pl-5 text-[15px] lg:block">
        Your AI Document Research Assistant
      </span>
      <div className="ml-auto flex min-w-0">
        <UserMenu user={user} />
      </div>
    </header>
  )
}
