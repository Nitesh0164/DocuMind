import { pageQuery, request } from './client.ts'
import type {
  AdminCleanups,
  AdminDailyCosts,
  AdminDocumentPage,
  AdminSummary,
  AdminUserPage,
} from './types.ts'

// Only an admin gets an answer from these. The server decides that, at every request.

export const ADMIN_ROWS_PER_PAGE = 10
export const ADMIN_DAYS = 30

export function getAdminSummary(signal: AbortSignal): Promise<AdminSummary> {
  return request('/admin/summary', { signal })
}

/** One entry for each of the last 30 days in UTC, today first. */
export function getAdminDailyCosts(signal: AbortSignal): Promise<{ days: AdminDailyCosts[] }> {
  return request(`/admin/costs/daily?days=${ADMIN_DAYS}`, { signal })
}

/** The newest accounts first. `cursor` is the `next_cursor` of the page before. */
export function listAdminUsers(cursor: string | null, signal: AbortSignal): Promise<AdminUserPage> {
  return request(`/admin/users?${pageQuery(ADMIN_ROWS_PER_PAGE, cursor)}`, { signal })
}

/** The newest documents of all users first. */
export function listAdminDocuments(
  cursor: string | null,
  signal: AbortSignal,
): Promise<AdminDocumentPage> {
  return request(`/admin/documents?${pageQuery(ADMIN_ROWS_PER_PAGE, cursor)}`, { signal })
}

/** The files and vectors of deleted documents that are not removed, or not checked, yet. */
export function getAdminCleanups(signal: AbortSignal): Promise<AdminCleanups> {
  return request('/admin/cleanups', { signal })
}
