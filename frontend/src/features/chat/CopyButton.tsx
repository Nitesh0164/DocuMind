import { useEffect, useState } from 'react'
import type { ChatSource } from '@/api/types'
import { CheckIcon, CloseIcon, CopyIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { getCopyText } from './sources.ts'

const STATES = {
  ready: { label: 'Copy the answer', Icon: CopyIcon },
  copied: { label: 'Copied', Icon: CheckIcon },
  failed: { label: 'The browser did not allow copying', Icon: CloseIcon },
}

export function CopyButton({ answer, sources }: { answer: string; sources: ChatSource[] }) {
  const [state, setState] = useState<keyof typeof STATES>('ready')
  const { label, Icon } = STATES[state]

  useEffect(() => {
    if (state === 'ready') return
    const timer = setTimeout(() => setState('ready'), 2_000)
    return () => clearTimeout(timer)
  }, [state])

  async function copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(getCopyText(answer, sources))
      setState('copied')
    } catch {
      setState('failed')
    }
  }

  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        aria-label={STATES.ready.label}
        title={label}
        onClick={() => void copy()}
        className="text-muted-foreground size-9"
      >
        <Icon width={18} height={18} />
      </Button>
      <span role="status" className="text-[13px]">
        {state !== 'ready' && label}
      </span>
    </>
  )
}
