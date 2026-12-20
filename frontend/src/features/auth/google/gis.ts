// Google Identity Services: the script of Google that draws the official button and opens
// Google's own window. Only this file loads it.

/** What Google hands to our callback after the user has chosen an account. */
export interface GoogleCredentialResponse {
  /** The ID token: a text that Google has signed. */
  credential?: unknown
}

export interface GoogleIdConfiguration {
  client_id: string
  callback: (response: GoogleCredentialResponse) => void
  nonce: string
  /** Never log anybody in without a click. */
  auto_select: false
  /** Google's window opens on top of our page. The page itself stays where it is. */
  ux_mode: 'popup'
}

export interface GoogleButtonOptions {
  type: 'standard'
  theme: 'outline'
  size: 'large'
  text: 'continue_with'
  shape: 'rectangular'
  logo_alignment: 'left'
  /** In pixels, as a text. Google allows at most 400. */
  width: string
  locale: string
}

/** The part of `google.accounts.id` that we use. `prompt()` is missing on purpose: it
 * would show One Tap, the window of Google that appears without a click. */
export interface GoogleIdentity {
  initialize(configuration: GoogleIdConfiguration): void
  renderButton(parent: HTMLElement, options: GoogleButtonOptions): void
}

declare global {
  interface Window {
    google?: { accounts?: { id?: GoogleIdentity } }
  }
}

// It must come from Google itself. Google does not support a copy on our own server.
const SCRIPT_URL = 'https://accounts.google.com/gsi/client'
const TIMEOUT_MS = 10_000

/** Only while the script is on its way, so that two callers share one <script>. */
let loading: Promise<GoogleIdentity> | null = null
/** Stops waiting for the script that is on its way. */
let abandon: (() => void) | null = null

export function getGoogle(): GoogleIdentity | undefined {
  return window.google?.accounts?.id
}

/** Adds the script to the page, once. Fails if it is blocked, missing or too slow. */
export function loadGoogle(): Promise<GoogleIdentity> {
  const ready = getGoogle()
  if (ready) return Promise.resolve(ready)

  loading ??= new Promise<GoogleIdentity>((resolve, reject) => {
    const script = document.createElement('script')
    const fail = () => {
      // Removed, so that the next try adds a new one. A failed <script> never loads again.
      script.remove()
      reject(new Error('The script of Google could not be loaded'))
    }
    const timeout = setTimeout(fail, TIMEOUT_MS)
    abandon = () => {
      clearTimeout(timeout)
      script.remove()
    }
    script.src = SCRIPT_URL
    script.async = true
    script.onload = () => {
      clearTimeout(timeout)
      const google = getGoogle()
      if (google) resolve(google)
      else fail()
    }
    script.onerror = () => {
      clearTimeout(timeout)
      fail()
    }
    document.head.append(script)
  }).finally(() => {
    loading = null
    abandon = null
  })
  return loading
}

/** For tests: forgets a script that is still on its way, as a new tab would. */
export function resetGoogleScript(): void {
  abandon?.()
  abandon = null
  loading = null
}
