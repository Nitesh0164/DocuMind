import { cn } from '@/lib/utils'
import { LayersIcon } from './icons.tsx'

/** The design has two sizes: a small one for login and registration, and one for the app. */
export function Logo({ small = false }: { small?: boolean }) {
  const size = small ? 30 : 34
  return (
    <span className={cn('flex items-center', small ? 'gap-2.5' : 'gap-3')}>
      <LayersIcon width={size} height={size} strokeWidth={2} />
      <span
        className={cn(
          'font-bold tracking-[-0.02em]',
          // Very narrow screens have no room for the name next to the user and "Log out".
          small ? 'text-[22px]' : 'text-[26px] max-[359px]:sr-only',
        )}
      >
        DocuMind
      </span>
    </span>
  )
}
