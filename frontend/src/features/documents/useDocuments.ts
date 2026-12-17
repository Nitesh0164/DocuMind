import { useQuery } from '@tanstack/react-query'
import { listDocuments } from '@/api/documents'
import type { UserDocument } from '@/api/types'

export const DOCUMENTS_KEY = ['documents']
/** The API returns only the newest ones. */
export const MAX_LISTED = 100
const POLL_MS = 2_000

/** Only PDFs are processed so far. A waiting image or video would keep us asking forever. */
function isInProgress(document: UserDocument): boolean {
  return (
    document.type === 'pdf' && (document.status === 'queued' || document.status === 'processing')
  )
}

/** The documents of the user. While one is processed, it asks for news every two seconds. */
export function useDocuments() {
  return useQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: ({ signal }) => listDocuments(signal),
    staleTime: 5_000, // the sidebar and the page share one request
    refetchInterval: (query) => (query.state.data?.some(isInProgress) ? POLL_MS : false),
  })
}
