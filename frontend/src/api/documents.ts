import { ApiError, pageQuery, request, requestAndRead, requestAnswer } from './client.ts'
import type { DocumentPage, UserDocument } from './types.ts'

// The server allows 5 minutes. A little more here, so that its own answer still arrives.
const UPLOAD_TIMEOUT_MS = 330_000
const VIDEO_TIMEOUT_MS = 120_000 // for up to 20 MB

const DOCUMENTS_PER_PAGE = 20

/** The newest first. `cursor` is the `next_cursor` of the page before. */
export function listDocuments(cursor: string | null, signal: AbortSignal): Promise<DocumentPage> {
  return request(`/documents?${pageQuery(DOCUMENTS_PER_PAGE, cursor)}`, { signal })
}

/** The small preview of an image. */
export function loadThumbnail(documentId: string, signal: AbortSignal): Promise<Blob> {
  return requestAndRead(`/documents/${documentId}/thumbnail`, { signal }, (response) =>
    response.blob(),
  )
}

/** The video itself. The server sends it only to its owner, so it needs the login. */
export function loadVideo(documentId: string, signal: AbortSignal): Promise<Blob> {
  return requestAndRead(
    `/documents/${documentId}/video`,
    { signal, timeoutMs: VIDEO_TIMEOUT_MS },
    (response) => response.blob(),
  )
}

/** True if the server says that the user has no such document: it was deleted. */
export function isDocumentGone(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404 && error.code === 'document_not_found'
}

/**
 * Deletes a document for good. The server answers without a body.
 *
 * "No such document" counts as done: it was deleted in another tab, or the answer to the
 * first try got lost. Either way, it is gone, and that is what the user asked for.
 */
export async function deleteDocument(documentId: string): Promise<void> {
  try {
    await requestAndRead(`/documents/${documentId}`, { method: 'DELETE' }, () => Promise.resolve())
  } catch (error) {
    if (!isDocumentGone(error)) throw error
  }
}

export interface UploadResult {
  document: UserDocument
  /** False if the user already had this file. If it had failed, it is now processed again. */
  isNew: boolean
}

export async function uploadDocument(file: File, signal: AbortSignal): Promise<UploadResult> {
  const form = new FormData()
  form.append('file', file)
  const { status, data } = await requestAnswer<UserDocument>('/documents', {
    method: 'POST',
    form,
    signal,
    timeoutMs: UPLOAD_TIMEOUT_MS,
  })
  return { document: data, isNew: status === 201 }
}
