import { useQuery } from '@tanstack/react-query'
import { getAuthProviders, type AuthProviders } from '@/api/auth'

/**
 * What the server offers to somebody who is not logged in: login with Google, and making
 * a new account. undefined until the answer is here, and for ever if none comes.
 */
export function useAuthProviders(): AuthProviders | undefined {
  return useQuery({
    queryKey: ['auth', 'providers'],
    // Without the signal of the query: React StrictMode removes the component and shows
    // it again, and a request that can be cancelled would be cancelled and sent twice.
    queryFn: getAuthProviders,
    staleTime: Infinity, // switches of the server, which do not change while a tab is open
    // No answer means: no Google button, and the forms as always. They do not wait for this.
    retry: false,
  }).data
}
