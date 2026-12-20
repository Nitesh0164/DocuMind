import { QueryClient } from '@tanstack/react-query'
import { ApiError } from '@/api/client'

const MAX_RETRIES = 2
// The server works, and has refused on purpose: it cannot count requests right now.
// Asking again at once would only add load. The user sees the message and can try again.
const REFUSED_FOR_NOW = 'rate_limit_unavailable'

/**
 * The IDs of the documents that were deleted in this tab. Nobody asks the server for
 * this list: the app writes it down itself, so that the sources of answers which are still
 * on the screen can say "deleted". A logout empties it with the rest of the cache.
 */
export const DELETED_DOCUMENTS_KEY = ['deleted-documents']

export function createQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        // Try again only if it can help: no answer, or a problem of the server. A "no"
        // such as 401 or 404 stays a "no". Changes (mutations) are never repeated.
        retry: (failures, error) =>
          failures < MAX_RETRIES &&
          error instanceof ApiError &&
          (error.status === 0 || error.status >= 500) &&
          error.code !== REFUSED_FOR_NOW,
      },
    },
  })
  // Kept as long as the tab lives, also while no page looks at it.
  client.setQueryDefaults(DELETED_DOCUMENTS_KEY, {
    queryFn: (): string[] => [],
    staleTime: Infinity,
    gcTime: Infinity,
  })
  return client
}
