import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useSyncExternalStore, type ReactNode } from 'react'
import { getCurrentUser } from '@/api/auth'
import { getSessionState, subscribeToSession } from '@/api/session'
import { AuthContext, type Auth } from './auth-context.ts'

/** Tells the whole app who is logged in. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const { session, expired } = useSyncExternalStore(subscribeToSession, getSessionState)

  // Throw away everything we loaded, so that the next user of this tab cannot see it.
  useEffect(() => subscribeToSession(() => queryClient.clear()), [queryClient])

  const me = useQuery({
    queryKey: ['me'],
    queryFn: ({ signal }) => getCurrentUser(signal),
    enabled: session !== null,
    staleTime: Infinity, // an account does not change while it is used
  })

  let auth: Auth
  if (!session) {
    auth = { status: 'signed_out', expired }
  } else if (me.data) {
    auth = { status: 'signed_in', user: me.data }
  } else if (me.isError && !me.isFetching) {
    auth = { status: 'error', message: me.error.message, retry: () => void me.refetch() }
  } else {
    auth = { status: 'loading' }
  }

  return <AuthContext.Provider value={auth}>{children}</AuthContext.Provider>
}
