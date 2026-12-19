import { useInfiniteQuery, type InfiniteData } from '@tanstack/react-query'
import { useMemo } from 'react'
import { listDocuments } from '@/api/documents'
import type { DocumentPage, UserDocument } from '@/api/types'

export const DOCUMENTS_KEY = ['documents']
/** What the cache holds: the pages that were loaded so far, the newest documents first. */
export type DocumentPages = InfiniteData<DocumentPage, string | null>
const POLL_MS = 2_000
/** After a request that failed. The server has a problem, or has told us to wait. */
const POLL_AFTER_PROBLEM_MS = 15_000

function isInProgress({ status }: UserDocument): boolean {
  return status === 'queued' || status === 'processing'
}

/**
 * The documents of the user, page by page. The sidebar and the page share them.
 * While one of the loaded documents is processed, it asks for news.
 */
export function useDocuments() {
  const query = useInfiniteQuery({
    queryKey: DOCUMENTS_KEY,
    queryFn: ({ pageParam, signal }) => listDocuments(pageParam, signal),
    // A cursor is the place where the next page starts. The server gives it with each page.
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    staleTime: 5_000, // the sidebar and the page share one request
    refetchInterval: (query) => {
      const pages = query.state.data?.pages
      if (!pages?.some(({ items }) => items.some(isInProgress))) return false
      if (query.state.status === 'error') return POLL_AFTER_PROBLEM_MS
      // News for every loaded page costs one request per page. With more pages we ask
      // less often, so the requests per minute stay the same and below the rate limit.
      return POLL_MS * pages.length
    },
  })
  const pages = query.data?.pages
  const documents = useMemo(() => pages?.flatMap(({ items }) => items), [pages])
  // The page that was loaded last knows best.
  return { query, documents, total: pages?.at(-1)?.total }
}

/** Puts a new document at the top, where the server will list it as well. */
export function withNewDocument(all: DocumentPages, document: UserDocument): DocumentPages {
  // The list may have been loaded again in the meantime, and then it is there already.
  if (all.pages.some(({ items }) => items.some(({ id }) => id === document.id))) return all
  return {
    ...all,
    pages: all.pages.map((page, index) => ({
      ...page,
      items: index === 0 ? [document, ...page.items] : page.items,
      total: page.total + 1,
    })),
  }
}
