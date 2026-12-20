import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { getAuthProviders } from '@/api/auth'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import {
  attachGoogleSignIn,
  drawGoogleButton,
  getGoogleSignInState,
  retryGoogleSignIn,
  subscribeToGoogleSignIn,
} from './sign-in.ts'

const MAX_WIDTH = 400 // the widest button that Google draws

/** The width of `element` in pixels, also after the window has changed its size. */
function useWidth(element: HTMLElement | null): number {
  const [width, setWidth] = useState(MAX_WIDTH)
  useEffect(() => {
    // Tests have no layout, so they keep the widest button.
    if (!element || typeof ResizeObserver === 'undefined') return
    // Calls back once at the start, and then after each change.
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.min(MAX_WIDTH, Math.floor(entry.contentRect.width)))
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [element])
  return width
}

function GoogleButton({ clientId }: { clientId: string }) {
  const { phase, version, error } = useSyncExternalStore(
    subscribeToGoogleSignIn,
    getGoogleSignInState,
  )
  const [row, setRow] = useState<HTMLDivElement | null>(null)
  const slot = useRef<HTMLDivElement>(null)
  const width = useWidth(row)

  // Says only "a button is on the page". Whether a nonce must be fetched is decided
  // there, so showing this component twice does not fetch two.
  useEffect(() => attachGoogleSignIn(clientId), [clientId])

  const isDrawn = phase === 'ready' || phase === 'signing_in'
  useEffect(() => {
    const parent = slot.current
    if (!parent || !isDrawn) return
    drawGoogleButton(parent, width)
    return () => parent.replaceChildren()
    // `version`: a new nonce needs a new button, because Google builds the nonce into it.
  }, [isDrawn, version, width])

  return (
    <div className="flex flex-col gap-3">
      <div className="text-muted-foreground flex items-center gap-3 text-[13px]">
        <span className="bg-border h-px flex-1" />
        or
        <span className="bg-border h-px flex-1" />
      </div>
      {error && <Alert kind="error">{error}</Alert>}
      {/* Always as high as the button of Google, so the page does not jump when it arrives. */}
      <div ref={setRow} className="relative flex h-10 items-center justify-center">
        {/* Google draws into this one. React never puts anything in it. */}
        <div ref={slot} className={cn(phase === 'signing_in' && 'invisible')} />
        {(phase === 'idle' || phase === 'preparing') && (
          <div
            role="status"
            aria-label="Loading Google sign-in"
            className="bg-secondary absolute inset-y-0 w-full max-w-[400px] animate-pulse rounded"
          />
        )}
        {phase === 'signing_in' && (
          <p role="status" className="text-muted-foreground absolute text-[15px]">
            Signing in with Google…
          </p>
        )}
        {phase === 'failed' && (
          <Button variant="outline" size="medium" className="h-10" onClick={retryGoogleSignIn}>
            Try Google sign-in again
          </Button>
        )}
      </div>
    </div>
  )
}

/**
 * "Continue with Google", below the button of login and registration. Shows nothing at
 * all unless the server says that it has such a login.
 */
export function GoogleSignIn() {
  const providers = useQuery({
    queryKey: ['auth', 'providers'],
    // Without the signal of the query: React StrictMode removes this component and shows
    // it again, and a request that can be cancelled would be cancelled and sent twice.
    queryFn: getAuthProviders,
    staleTime: Infinity, // a switch of the server, which does not change while a tab is open
    // No answer means no button. The forms for email and password do not wait for this.
    retry: false,
  })
  const clientId = providers.data?.google?.client_id
  return clientId ? <GoogleButton clientId={clientId} /> : null
}
