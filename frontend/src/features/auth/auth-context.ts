import { createContext, useContext } from 'react'
import type { User } from '@/api/types'

export type Auth =
  | { status: 'loading' }
  /** `expired` is true if the login ended by itself, and not with the logout button. */
  | { status: 'signed_out'; expired: boolean }
  | { status: 'signed_in'; user: User }
  /** There is a login, but we could not ask the server whose it is. */
  | { status: 'error'; message: string; retry: () => void }

export const AuthContext = createContext<Auth | null>(null)

export function useAuth(): Auth {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('useAuth needs an AuthProvider above it')
  return auth
}

/** The words of the server for the same thing, so the page and an error say it alike. */
export const DEMO_HINT = 'The demo account cannot upload or delete documents.'

/**
 * A demo account is shared by many visitors: it reads and asks, and changes no document.
 *
 * This only greys out what would end in an error. What protects the documents is the
 * server: it answers every upload and delete of such an account with 403.
 */
export function useIsDemo(): boolean {
  const auth = useAuth()
  return auth.status === 'signed_in' && auth.user.role === 'demo'
}
