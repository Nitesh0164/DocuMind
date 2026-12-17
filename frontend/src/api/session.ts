// Remembers who is logged in. Only this file touches the stored tokens.

import type { TokenPair } from './types.ts'

const STORAGE_KEY = 'documind.refresh_token'

/**
 * One login, from its start to its end.
 *
 * A login never comes back: the next one is a new object. So a late answer to a request of
 * the old one can change only the old object, and cannot log anybody in again.
 */
export class Session {
  readonly refreshToken: string
  /** Lives only in memory. After a reload of the page, it is fetched again. */
  accessToken: string | null
  /** The refresh that is running right now, so that all requests can share it. */
  refreshing: Promise<string> | null = null
  private readonly controller = new AbortController()

  constructor(refreshToken: string, accessToken: string | null) {
    this.refreshToken = refreshToken
    this.accessToken = accessToken
  }

  /** Cancels all requests of this login when it ends. */
  get signal(): AbortSignal {
    return this.controller.signal
  }

  end(): void {
    this.accessToken = null
    this.controller.abort()
  }
}

export interface SessionState {
  session: Session | null
  /** True if the last login ended by itself. Then the login page explains it. */
  expired: boolean
}

function restore(): Session | null {
  // sessionStorage belongs to one tab and is empty after the tab is closed.
  const refreshToken = sessionStorage.getItem(STORAGE_KEY)
  return refreshToken ? new Session(refreshToken, null) : null
}

let state: SessionState = { session: restore(), expired: false }
const listeners = new Set<() => void>()

function change(next: SessionState): void {
  state.session?.end()
  state = next
  for (const listener of listeners) {
    listener()
  }
}

export function getSessionState(): SessionState {
  return state
}

/** Calls `listener` after each login and logout. Returns a function that stops it. */
export function subscribeToSession(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function startSession(tokens: TokenPair): void {
  sessionStorage.setItem(STORAGE_KEY, tokens.refresh_token)
  change({ session: new Session(tokens.refresh_token, tokens.access_token), expired: false })
}

export function logOut(): void {
  sessionStorage.removeItem(STORAGE_KEY)
  change({ session: null, expired: false })
}

/** Ends `session` because the server does not accept it any more. */
export function expireSession(session: Session): void {
  // Late news about an old login must not end the current one.
  if (state.session !== session) return
  sessionStorage.removeItem(STORAGE_KEY)
  change({ session: null, expired: true })
}
