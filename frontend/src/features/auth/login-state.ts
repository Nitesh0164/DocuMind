/** What other pages can hand over to the login page. It is not part of the address. */
export interface LoginPageState {
  /** The page to open after the login. Only our own code can set it. */
  returnTo?: string
  /** Set after a registration whose automatic login did not work. */
  registeredEmail?: string
}

export function getLoginState(state: unknown): LoginPageState {
  return (state as LoginPageState | null) ?? {}
}

export function getReturnPath(state: unknown): string {
  return getLoginState(state).returnTo ?? '/'
}
