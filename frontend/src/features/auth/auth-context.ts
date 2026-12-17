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
