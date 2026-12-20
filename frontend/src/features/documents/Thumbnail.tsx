import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { isDocumentGone, loadThumbnail } from '@/api/documents'

interface ThumbnailProps {
  documentId: string
  filename: string
}

/** The preview of an uploaded image. Without one, nothing is shown: the file name is enough. */
export function Thumbnail({ documentId, filename }: ThumbnailProps) {
  const {
    data: file,
    error,
    isPending,
  } = useQuery({
    queryKey: ['thumbnail', documentId],
    queryFn: ({ signal }) => loadThumbnail(documentId, signal),
    staleTime: Infinity, // a document never changes
  })

  // An <img> cannot send our login, and an address that contains it could be copied. So we
  // load the file ourselves, and give the image an address that only this tab knows.
  const image = useRef<HTMLImageElement>(null)
  useEffect(() => {
    if (!file || !image.current) return
    const url = URL.createObjectURL(file)
    image.current.src = url
    return () => URL.revokeObjectURL(url) // otherwise the file stays in the memory
  }, [file])

  if (isPending) return <div aria-hidden="true" className="bg-secondary h-40 rounded-xl" />
  // Deleted in another tab, or before this chat was opened. Say so, as the sources do.
  if (isDocumentGone(error)) {
    return <p className="text-[13px] font-semibold">This document was deleted.</p>
  }
  if (!file) return null
  return (
    <img
      ref={image}
      alt={`Preview of ${filename}`}
      className="bg-secondary h-40 w-full rounded-xl object-contain"
    />
  )
}
