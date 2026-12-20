import type { UIEvent } from 'react'

/** How long the scrollbar stays after the last movement, in milliseconds. */
export const SCROLLBAR_STAYS_MS = 900

const timers = new WeakMap<HTMLElement, ReturnType<typeof setTimeout>>()

/**
 * For `onScroll` of a box with the class "scrollbar-slim". While the box scrolls, and a
 * moment longer, it carries the attribute `data-scrolling`. The CSS shows the scrollbar only
 * then. CSS alone cannot know that something scrolls.
 *
 * The attribute is set on the element itself and not kept in React state: a scroll event
 * comes many times per second, and nothing else on the page must be drawn again for it.
 */
export function markScrolling({ currentTarget: box }: UIEvent<HTMLElement>): void {
  box.dataset.scrolling = ''
  clearTimeout(timers.get(box))
  timers.set(
    box,
    setTimeout(() => {
      delete box.dataset.scrolling
      timers.delete(box)
    }, SCROLLBAR_STAYS_MS),
  )
}
