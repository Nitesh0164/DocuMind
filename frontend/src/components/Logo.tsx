import { LayersIcon } from './icons.tsx'

export function Logo() {
  return (
    <span className="flex items-center gap-3">
      <LayersIcon width={34} height={34} strokeWidth={2} />
      <span className="text-[26px] font-bold tracking-[-0.02em]">DocuMind</span>
    </span>
  )
}
