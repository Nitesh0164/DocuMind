import { createContext, useContext } from 'react'

export interface Upload {
  id: number
  filename: string
  status: 'waiting' | 'uploading' | 'duplicate' | 'failed'
  /** Says what happened. Only for "duplicate" and "failed". */
  message?: string
}

export interface Uploads {
  /** A new document leaves this list as soon as it is in the list of documents. */
  uploads: Upload[]
  /** For screen readers: the last thing that happened. */
  announcement: string
  /** false for a demo account. Then no file is taken, and the picker does not open. */
  canUpload: boolean
  isDraggingFiles: boolean
  openFilePicker: () => void
  dismiss: (id: number) => void
}

export const UploadContext = createContext<Uploads | null>(null)

export function useUploads(): Uploads {
  const uploads = useContext(UploadContext)
  if (!uploads) throw new Error('useUploads() needs an <UploadProvider> around it')
  return uploads
}
