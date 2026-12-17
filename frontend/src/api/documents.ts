import { request, requestAnswer } from './client.ts'
import type { UserDocument } from './types.ts'

// The server allows 5 minutes. A little more here, so that its own answer still arrives.
const UPLOAD_TIMEOUT_MS = 330_000

/** The newest first, at most 100. */
export async function listDocuments(signal: AbortSignal): Promise<UserDocument[]> {
  return (await request<{ items: UserDocument[] }>('/documents', { signal })).items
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
