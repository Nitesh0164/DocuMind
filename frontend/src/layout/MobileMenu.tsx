import { Dialog } from 'radix-ui'
import { useEffect, useState } from 'react'
import { CloseIcon, MenuIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { markScrolling } from '@/lib/scrolling'
import { Sidebar } from './Sidebar.tsx'

/** On small screens, the sidebar slides in from the left. */
export function MobileMenu() {
  const [isOpen, setIsOpen] = useState(false)

  // If the window gets wide, the normal sidebar appears. An open menu would still block the page.
  useEffect(() => {
    const wide = window.matchMedia('(min-width: 768px)')
    const close = () => setIsOpen(false)
    wide.addEventListener('change', close)
    return () => wide.removeEventListener('change', close)
  }, [])

  return (
    <Dialog.Root open={isOpen} onOpenChange={setIsOpen}>
      <Dialog.Trigger asChild>
        <Button variant="ghost" size="icon" aria-label="Open the menu" className="md:hidden">
          <MenuIcon width={22} height={22} />
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 bg-black/40" />
        <Dialog.Content
          aria-describedby={undefined}
          onScroll={markScrolling}
          className="bg-background scrollbar-slim fixed inset-y-0 left-0 flex w-[300px] max-w-[85vw] flex-col overflow-y-auto p-2.5"
        >
          <div className="flex shrink-0 items-center justify-between pl-5">
            <Dialog.Title className="text-xl font-semibold">Menu</Dialog.Title>
            <Dialog.Close asChild>
              <Button variant="ghost" size="icon" aria-label="Close the menu">
                <CloseIcon />
              </Button>
            </Dialog.Close>
          </div>
          <Sidebar onNavigate={() => setIsOpen(false)} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
