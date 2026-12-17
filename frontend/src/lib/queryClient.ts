import { QueryClient } from '@tanstack/react-query'
import { ApiError } from '@/api/client'

const MAX_RETRIES = 2

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // Try again only if it can help: no answer, or a problem of the server. A "no"
        // such as 401 or 404 stays a "no". Changes (mutations) are never repeated.
        retry: (failures, error) =>
          failures < MAX_RETRIES &&
          error instanceof ApiError &&
          (error.status === 0 || error.status >= 500),
      },
    },
  })
}
