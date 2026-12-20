import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type SyntheticEvent } from 'react'
import { isDocumentGone, loadVideo } from '@/api/documents'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { PlayIcon } from '@/components/icons'
import { formatTimestamp } from '@/lib/format'

interface VideoPlayerProps {
  documentId: string
  filename: string
  /** Where the cited part starts, in seconds. */
  start: number
}

/** Two sources can be parts of the same video. Nobody wants to hear both at once. */
function pauseOthers({ currentTarget }: SyntheticEvent): void {
  for (const other of document.querySelectorAll('video')) {
    if (other !== currentTarget) other.pause()
  }
}

/** A button that plays a video from the cited moment. */
export function VideoPlayer({ documentId, filename, start }: VideoPlayerProps) {
  // Loaded only when somebody wants to see it, because it can have 20 MB.
  const [isOpen, setIsOpen] = useState(false)
  const [isBroken, setIsBroken] = useState(false)
  const {
    data: file,
    error,
    isFetching,
    refetch,
  } = useQuery({
    queryKey: ['video', documentId],
    queryFn: ({ signal }) => loadVideo(documentId, signal),
    staleTime: Infinity, // a document never changes
    enabled: isOpen,
  })

  // As for the thumbnail: a <video> cannot send our login, so we load the file ourselves.
  const player = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    if (!isOpen || !file || !player.current) return
    const url = URL.createObjectURL(file)
    player.current.src = url
    return () => URL.revokeObjectURL(url) // otherwise the file stays in the memory
  }, [isOpen, file])

  function play(): void {
    setIsOpen(true)
    if (error) void refetch()
    if (!player.current) return // it starts by itself when it is loaded
    player.current.currentTime = start
    // A browser may refuse to start a video. Then the user still has the controls.
    player.current.play().catch(() => undefined)
  }

  // Deleted in another tab, or before this chat was opened. There is nothing to try again.
  if (isOpen && isDocumentGone(error)) {
    return <p className="text-[13px] font-semibold">This document was deleted.</p>
  }

  return (
    <div className="flex flex-col items-start gap-2.5">
      <Button variant="outline" size="medium" disabled={isFetching} onClick={play}>
        <PlayIcon width={16} height={16} />
        {isFetching ? 'Loading the video…' : `Play from ${formatTimestamp(start)}`}
      </Button>
      {isOpen && error && !isFetching && <Alert kind="error">{error.message}</Alert>}
      {isOpen && file && (
        <video
          ref={player}
          aria-label={`Video ${filename}`}
          controls
          autoPlay
          playsInline
          onLoadedMetadata={({ currentTarget }) => {
            currentTarget.currentTime = start
          }}
          onPlay={pauseOthers}
          onError={() => setIsBroken(true)}
          hidden={isBroken}
          className="aspect-video w-full rounded-xl bg-black"
        />
      )}
      {isBroken && <Alert kind="error">Your browser cannot play this video.</Alert>}
    </div>
  )
}
