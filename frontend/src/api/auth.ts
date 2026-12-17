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
