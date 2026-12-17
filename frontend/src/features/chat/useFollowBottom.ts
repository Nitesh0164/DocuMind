import { useEffect, useRef, type RefObject } from 'react'

/**
 * Keeps the end of the conversation in view while an answer grows.
 *
 * If the user has scrolled up to read something, the page stays there. A new question
 * (`questionId`) always scrolls down.
 */
export function useFollowBottom(questionId: unknown, content: unknown): RefObject<HTMLDivElement> {
  const bottom = useRef<HTMLDivElement>(null)
  const isInView = useRef(true)

  useEffect(() => {
    if (!bottom.current) return
    const observer = new IntersectionObserver(([entry]) => {
      isInView.current = entry?.isIntersecting ?? true
    })
    observer.observe(bottom.current)
    return () => observer.disconnect()
  }, [])

  // The observer reports after the browser has drawn. So this still sees how it was before.
  useEffect(() => {
    if (isInView.current) bottom.current?.scrollIntoView({ block: 'end' })
  }, [content])

  useEffect(() => {
    if (questionId !== undefined) bottom.current?.scrollIntoView({ block: 'end' })
  }, [questionId])

  return bottom
}
