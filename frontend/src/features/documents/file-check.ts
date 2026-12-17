/** Must be the same as MAX_UPLOAD_MB of the backend, which has the last word. */
export const MAX_UPLOAD_MB = 20

/** Finds problems before the file is sent. The server also looks into the file itself. */
export function checkFile(file: File): string | null {
  if (!file.name.toLowerCase().endsWith('.pdf')) return 'Only PDF files are supported.'
  if (file.size === 0) return 'The file is empty.'
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return `The file is larger than ${MAX_UPLOAD_MB} MB.`
  return null
}
