import { useEffect, useRef, useState } from 'react'

function hasFiles(event: DragEvent): boolean {
  return event.dataTransfer?.types.includes('Files') ?? false // and not some marked text
}

/**
 * Takes files that are dropped anywhere on the page. Returns true while they hover over it.
 *
 * The whole page, because a browser opens a file that misses the right place, and the app
 * would be gone.
 */
export function useFileDrop(onDrop: (files: File[]) => void): boolean {
  const [isDragging, setIsDragging] = useState(false)
  const latestOnDrop = useRef(onDrop)
  useEffect(() => {
    latestOnDrop.current = onDrop
  })

  useEffect(() => {
    function handleDragOver(event: DragEvent): void {
      if (!hasFiles(event)) return
      event.preventDefault() // says "you can drop it here"
      setIsDragging(true)
    }
    function handleDragLeave(event: DragEvent): void {
      // Moving from one element to the next is also a "leave". Outside, there is no next one.
      if (event.relatedTarget === null) setIsDragging(false)
    }
    function handleDrop(event: DragEvent): void {
      if (!hasFiles(event)) return
      event.preventDefault()
      setIsDragging(false)
      latestOnDrop.current([...(event.dataTransfer?.files ?? [])])
    }
    window.addEventListener('dragover', handleDragOver)
    window.addEventListener('dragleave', handleDragLeave)
    window.addEventListener('drop', handleDrop)
    return () => {
      window.removeEventListener('dragover', handleDragOver)
      window.removeEventListener('dragleave', handleDragLeave)
      window.removeEventListener('drop', handleDrop)
    }
  }, [])

  return isDragging
}
