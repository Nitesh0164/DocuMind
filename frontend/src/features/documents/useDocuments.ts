import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from '@tanstack/react-query'
import { useMemo } from 'react'
import { deleteDocument, listDocuments } from '@/api/documents'
import type { DocumentPage, UserDocument } from '@/api/types'
import { DELETED_DOCUMENTS_KEY } from '@/lib/queryClient'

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

/** Takes a deleted document out of the pages that are loaded, and counts one less. */
export function withoutDocument(all: DocumentPages, documentId: string): DocumentPages {
  // The list may have been loaded again in the meantime, and then it is gone already.
  if (!all.pages.some(({ items }) => items.some(({ id }) => id === documentId))) return all
  return {
    ...all,
    pages: all.pages.map((page) => ({
      ...page,
      items: page.items.filter(({ id }) => id !== documentId),
      total: Math.max(0, page.total - 1),
    })),
  }
}

/**
 * Deletes one document on the server, and then everything this tab remembers of it.
 *
 * The list changes only after the server has said yes. Until then the document is still
 * there, and showing it as gone would be a lie if the request fails.
 */
export function useDeleteDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id }: UserDocument) => deleteDocument(id),
    onSuccess: (_, { id }) => {
      queryClient.setQueryData<DocumentPages>(
        DOCUMENTS_KEY,
        (all) => all && withoutDocument(all, id),
      )
      queryClient.setQueryData<string[]>(DELETED_DOCUMENTS_KEY, (ids = []) => [...ids, id])
      // The picture and the video were loaded as files. They must leave the memory too.
      queryClient.removeQueries({ queryKey: ['thumbnail', id] })
      queryClient.removeQueries({ queryKey: ['video', id] })
      // The server knows best, for example which document moves up from the next page.
      void queryClient.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
}

/** The documents that were deleted in this tab since the login. */
export function useDeletedDocuments(): string[] {
  return useQuery<string[]>({ queryKey: DELETED_DOCUMENTS_KEY }).data ?? []
}
