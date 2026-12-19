import { useQuery } from '@tanstack/react-query'
import { listDocuments } from '@/api/documents'
import type { UserDocument } from '@/api/types'

export const DOCUMENTS_KEY = ['documents']
/** The API returns only the newest ones. */
export const MAX_LISTED = 100
const POLL_MS = 2_000
/** After a request that failed. The server has a problem, or has told us to wait. */
const POLL_AFTER_PROBLEM_MS = 15_000

function isInProgress({ status }: UserDocument): boolean {
  return status === 'queued' || status === 'processing'
}

/** The documents of the user. While one is processed, it asks for news every two seconds. */
export function useDocuments() {
  return useQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: ({ signal }) => listDocuments(signal),
    staleTime: 5_000, // the sidebar and the page share one request
    refetchInterval: (query) => {
      if (!query.state.data?.some(isInProgress)) return false
      return query.state.status === 'error' ? POLL_AFTER_PROBLEM_MS : POLL_MS
    },
  })
}
