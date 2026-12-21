import { request, requestPublic } from './client.ts'
import { startSession } from './session.ts'
import type { TokenPair, User } from './types.ts'

export interface Credentials {
  email: string
  password: string
}

export interface NewAccount extends Credentials {
  full_name: string
}

export function register(account: NewAccount): Promise<User> {
  return requestPublic<User>('/auth/register', { method: 'POST', json: account })
}

export async function logIn(credentials: Credentials): Promise<void> {
  startSession(
    await requestPublic<TokenPair>('/auth/login', { method: 'POST', json: credentials }),
  )
}

export function getCurrentUser(signal: AbortSignal): Promise<User> {
  return request<User>('/auth/me', { signal })
}

/** Which ways to log in exist besides email and password. */
export interface AuthProviders {
  /** null: this server has no login with Google. The ID is public. */
  google: { client_id: string } | null
  /** false: the owner makes the accounts, and nobody can register. Missing means true. */
  registration?: boolean
}

export function getAuthProviders(): Promise<AuthProviders> {
  return requestPublic<AuthProviders>('/auth/providers')
}

/** The start of one login with Google. Both texts work once, for `expires_in` seconds. */
export interface GoogleLoginStart {
  /** Goes to Google, and comes back inside the token that Google signs. */
  nonce: string
  /** Never leaves the memory of this page, except to go back to our server with the token. */
  secret: string
  expires_in: number
}

export function startGoogleLogin(): Promise<GoogleLoginStart> {
  return requestPublic<GoogleLoginStart>('/auth/google/nonce', { method: 'POST' })
}

/** `credential` is the token that Google gave to this page. Ends like a password login. */
export async function logInWithGoogle(credential: string, secret: string): Promise<void> {
  startSession(
    await requestPublic<TokenPair>('/auth/google', {
      method: 'POST',
      json: { credential, secret },
    }),
  )
}
