import { DropdownMenu } from 'radix-ui'
import { logOut } from '@/api/session'
import type { User } from '@/api/types'
import { ChevronDownIcon } from '@/components/icons'
import { getInitials } from '@/lib/initials'

export function UserMenu({ user }: { user: User }) {
  const name = user.full_name ?? user.email // old accounts have no name
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger
        title={name}
        className="hover:bg-secondary flex h-11 min-w-0 cursor-pointer items-center gap-2.5 rounded-xl px-1.5 text-[15px] font-semibold"
      >
        <span
          aria-hidden="true"
          className="bg-secondary flex size-[38px] shrink-0 items-center justify-center rounded-full text-base font-bold"
        >
          {getInitials(name)}
        </span>
        {/* Phones have no room for the name, but screen readers still say it. */}
        <span className="truncate max-sm:sr-only">{name}</span>
        <ChevronDownIcon width={16} height={16} className="shrink-0" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={6}
          className="bg-card min-w-52 max-w-[calc(100vw-2rem)] rounded-xl border p-1.5 shadow-lg"
        >
          <DropdownMenu.Label className="text-muted-foreground px-3 py-2 text-[13px] break-words">
            {user.email}
          </DropdownMenu.Label>
          <DropdownMenu.Item
            onSelect={logOut}
            className="data-highlighted:bg-secondary flex h-11 cursor-pointer items-center rounded-lg px-3 text-[15px] font-semibold outline-none"
          >
            Log out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}
