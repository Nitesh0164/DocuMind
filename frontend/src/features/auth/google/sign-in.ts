// The login with Google, from the page that offers it to the tokens of our own server.
//
// It lives outside of React, once for the whole tab. A component can be shown, removed and
// shown again (React StrictMode does that on purpose, and so does a change of the page).
// None of that may ask the server for a new nonce or set the script of Google up again.
//
// The secret of a login is only in the variables of this file. It is never written to
// sessionStorage, localStorage, a cookie, the address or the page.

import { logInWithGoogle, startGoogleLogin } from '@/api/auth'
import { ApiError } from '@/api/client'
import { getSessionState } from '@/api/session'
import { getGoogle, loadGoogle, resetGoogleScript, type GoogleCredentialResponse } from './gis.ts'

export interface GoogleSignInState {
  /**
   * idle: nothing has happened yet. preparing: the button is on its way. ready: it can be
   * clicked. signing_in: Google has answered, and our server is checking the answer.
   * failed: there is no button, and `error` says why.
   */
  phase: 'idle' | 'preparing' | 'ready' | 'signing_in' | 'failed'
  /** Grows each time the script of Google gets a new nonce. The button is then drawn again. */
  version: number
  /** What went wrong last, in words for the user. */
  error: string | null
}

/** One login that our server has started and that may still come back from Google. */
interface OpenLogin {
  nonce: string
  secret: string
  /** From here on, a new one is fetched before somebody clicks. */
  refreshAt: number
  /** From here on, the server refuses it. */
  expiresAt: number
}

// A login takes a moment: the user may have to type a password at Google. So a new nonce
// is fetched while the old one still has this much time left.
const REFRESH_EARLY_MS = 60_000
const MAX_BUTTON_WIDTH = 400 // the limit of Google
const MIN_BUTTON_WIDTH = 200

const IDLE: GoogleSignInState = { phase: 'idle', version: 0, error: null }

let state = IDLE
const listeners = new Set<() => void>()

/** How many buttons are on the page right now, and for which client ID. */
let attached = 0
let wantedClientId: string | null = null

/** The login that the script of Google is set up with. */
let current: (OpenLogin & { clientId: string }) | null = null
/** Every login that can still come back, by its nonce. The current one and, for a moment
 * after a refresh, the one before it: its window at Google may still be open. */
const open = new Map<string, OpenLogin>()
let preparing: Promise<void> | null = null
let refreshTimer: ReturnType<typeof setTimeout> | undefined
let lastCredential: string | null = null
/** Grows when everything starts again. Late answers of the time before are dropped. */
let epoch = 0

function set(next: GoogleSignInState): void {
  state = next
  for (const listener of listeners) {
    listener()
  }
}

export function getGoogleSignInState(): GoogleSignInState {
  return state
}

export function subscribeToGoogleSignIn(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function messageOf(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return 'Google sign-in could not be loaded. Check your connection, or log in with your email and password.'
  }
  // The server has switched it off since this page asked.
  if (error.status === 404) return 'Google sign-in is not available right now.'
  return error.message // written by our server for the user
}

/** True if the server has not used the nonce up: it did not look at the login at all. */
function canBeSentAgain(error: unknown): boolean {
  return (
    error instanceof ApiError && (error.status === 0 || error.status === 429 || error.status >= 500)
  )
}

/** Reads the nonce out of a token of Google. Only to find the secret that belongs to it:
 * nothing here is trusted. Our server checks the token. */
function nonceOf(credential: string): string | null {
  try {
    const payload = (credential.split('.')[1] ?? '').replace(/-/g, '+').replace(/_/g, '/')
    const bytes = Uint8Array.from(atob(payload), (character) => character.charCodeAt(0))
    const claims: unknown = JSON.parse(new TextDecoder().decode(bytes))
    if (typeof claims !== 'object' || claims === null || !('nonce' in claims)) return null
    return typeof claims.nonce === 'string' ? claims.nonce : null
  } catch {
    return null
  }
}

function forgetExpiredLogins(): void {
  for (const [nonce, login] of open) {
    if (login.expiresAt <= Date.now()) open.delete(nonce)
  }
}

/** Fetches a nonce and gives it to the script of Google. The only place that does either. */
async function prepare(clientId: string): Promise<void> {
  const startedIn = epoch
  // A button that still works stays while its follower is fetched.
  const hasWorkingButton = state.phase === 'ready' && current && current.expiresAt > Date.now()
  if (!hasWorkingButton && state.phase !== 'signing_in') set({ ...state, phase: 'preparing' })
  try {
    // The script first: if it is blocked, the server is not asked for a nonce at all.
    const google = await loadGoogle()
    const started = await startGoogleLogin()
    if (startedIn !== epoch) return

    const lifetime = started.expires_in * 1000
    const now = Date.now()
    const login = {
      nonce: started.nonce,
      secret: started.secret,
      // Never less than half of its life, so that a short one is not fetched in a loop.
      refreshAt: now + Math.max(lifetime - REFRESH_EARLY_MS, lifetime / 2),
      expiresAt: now + lifetime,
      clientId,
    }
    // Google keeps only the settings of the last call. A new nonce needs a new call, and
    // nothing else does: not a new page, and not a component that is shown again.
    google.initialize({
      client_id: clientId,
      nonce: login.nonce,
      callback: handleCredential,
      auto_select: false,
      ux_mode: 'popup',
    })
    forgetExpiredLogins()
    current = login
    open.set(login.nonce, login)
    clearTimeout(refreshTimer)
    refreshTimer = setTimeout(keepFresh, login.refreshAt - now)
    set({
      ...state,
      phase: state.phase === 'signing_in' ? 'signing_in' : 'ready',
      version: state.version + 1,
    })
  } catch (error) {
    if (startedIn !== epoch) return
    if (state.phase !== 'signing_in') set({ ...state, phase: 'failed', error: messageOf(error) })
  }
}

/** Makes sure that a button on the page has a nonce that still works. Does nothing if
 * that is the case already, or if nobody could click right now. */
function keepFresh(): void {
  if (attached === 0 || !wantedClientId || preparing) return
  // Logged in already: the login page is about to close, and nobody needs a nonce.
  if (getSessionState().session) return
  // After a failure, only the user starts a new try. The page never repeats by itself.
  if (state.phase === 'signing_in' || state.phase === 'failed') return
  // A tab in the background is not clicked. It gets its nonce when it is shown again.
  if (document.visibilityState === 'hidden') return
  if (current && current.clientId === wantedClientId && current.refreshAt > Date.now()) {
    if (state.phase !== 'ready') set({ ...state, phase: 'ready' })
    return
  }
  const mine = prepare(wantedClientId).finally(() => {
    if (preparing === mine) preparing = null
  })
  preparing = mine
}

async function finish(credential: string, login: OpenLogin): Promise<void> {
  const startedIn = epoch
  set({ ...state, phase: 'signing_in', error: null })
  try {
    await logInWithGoogle(credential, login.secret)
  } catch (error) {
    if (startedIn !== epoch) return
    if (canBeSentAgain(error)) {
      // The nonce is still good, so the same button works for the next click.
      open.set(login.nonce, login)
      set({ ...state, phase: 'ready', error: messageOf(error) })
      return
    }
    // The server has used the nonce up, or will not take it. The next click needs a new one.
    if (current?.nonce === login.nonce) current = null
    set({ ...state, phase: current ? 'ready' : 'preparing', error: messageOf(error) })
    keepFresh()
    return
  }
  // Logged in. Everything of this login is finished, and the next one starts from nothing.
  startOver()
}

/** What the script of Google calls after the user has chosen an account. */
function handleCredential(response: GoogleCredentialResponse): void {
  const credential = response.credential
  if (typeof credential !== 'string' || credential === '') return
  // Logged in already, for example with the password while Google's window was open.
  if (getSessionState().session) return
  // The same answer a second time, or a second answer while the first is being checked.
  if (state.phase === 'signing_in' || credential === lastCredential) return
  lastCredential = credential

  const nonce = nonceOf(credential)
  const login = nonce === null ? undefined : open.get(nonce)
  if (!nonce || !login) {
    // Not a login that this page has started, or one that we have given up already.
    // Without its secret, the server would refuse it anyway.
    set({ ...state, error: 'This sign-in with Google has expired. Please try again.' })
    return
  }
  open.delete(nonce) // a secret is sent once
  void finish(credential, login)
}

function startOver(): void {
  epoch += 1
  clearTimeout(refreshTimer)
  open.clear()
  current = null
  lastCredential = null
  set({ ...IDLE, version: state.version })
}

/**
 * Tells this file that a button for `clientId` is on the page now. Returns a function for
 * the moment when it is removed.
 */
export function attachGoogleSignIn(clientId: string): () => void {
  wantedClientId = clientId
  attached += 1
  if (attached === 1) {
    document.addEventListener('visibilitychange', keepFresh)
    // A message of the page before does not belong to this one. The nonce does: it is
    // still good, and this page can use it without asking the server.
    if (state.error !== null && state.phase !== 'signing_in') {
      set({ ...state, phase: state.phase === 'failed' ? 'idle' : state.phase, error: null })
    }
  }
  keepFresh()
  return () => {
    attached -= 1
    if (attached === 0) document.removeEventListener('visibilitychange', keepFresh)
  }
}

/** For the "Try again" button after the button of Google could not be shown. */
export function retryGoogleSignIn(): void {
  if (state.phase !== 'failed') return
  set({ ...state, phase: 'idle', error: null })
  keepFresh()
}

/** Asks the script of Google to draw its button into `parent`. */
export function drawGoogleButton(parent: HTMLElement, availableWidth: number): void {
  const width = Math.min(MAX_BUTTON_WIDTH, Math.max(MIN_BUTTON_WIDTH, Math.floor(availableWidth)))
  getGoogle()?.renderButton(parent, {
    type: 'standard',
    theme: 'outline',
    size: 'large',
    text: 'continue_with',
    shape: 'rectangular',
    logo_alignment: 'left',
    width: String(width),
    locale: 'en', // like the rest of the page
  })
}

/** For tests: forgets everything, as a new tab would. */
export function resetGoogleSignIn(): void {
  startOver()
  resetGoogleScript()
  document.removeEventListener('visibilitychange', keepFresh)
  attached = 0
  wantedClientId = null
  preparing = null
  state = IDLE
}
