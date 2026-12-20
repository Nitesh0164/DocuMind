import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import {
  getAdminCleanups,
  getAdminDailyCosts,
  getAdminSummary,
  listAdminDocuments,
  listAdminUsers,
} from '@/api/admin'

// The keys start with "admin". A logout empties the whole cache (see AuthProvider), so the
// next user of this browser tab never sees these numbers.
const STALE_AFTER_MS = 30_000
const CURSORS = {
  initialPageParam: null as string | null,
  getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
}

export function useAdminSummary() {
  return useQuery({
    queryKey: ['admin', 'summary'],
    queryFn: ({ signal }) => getAdminSummary(signal),
    staleTime: STALE_AFTER_MS,
  })
}

export function useAdminDailyCosts() {
  return useQuery({
    queryKey: ['admin', 'daily-costs'],
    queryFn: ({ signal }) => getAdminDailyCosts(signal),
    staleTime: STALE_AFTER_MS,
  })
}

export function useAdminUsers() {
  return useInfiniteQuery({
    queryKey: ['admin', 'users'],
    queryFn: ({ pageParam, signal }) => listAdminUsers(pageParam, signal),
    staleTime: STALE_AFTER_MS,
    ...CURSORS,
  })
}

export function useAdminDocuments() {
  return useInfiniteQuery({
    queryKey: ['admin', 'documents'],
    queryFn: ({ pageParam, signal }) => listAdminDocuments(pageParam, signal),
    staleTime: STALE_AFTER_MS,
    ...CURSORS,
  })
}

export function useAdminCleanups() {
  return useQuery({
    queryKey: ['admin', 'cleanups'],
    queryFn: ({ signal }) => getAdminCleanups(signal),
    staleTime: STALE_AFTER_MS,
  })
}
