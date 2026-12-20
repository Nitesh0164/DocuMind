import type { UIEvent } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { markScrolling, SCROLLBAR_STAYS_MS } from './scrolling.ts'

const scroll = (box: HTMLElement) => markScrolling({ currentTarget: box } as UIEvent<HTMLElement>)

describe('the mark of a box that scrolls', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('is there while the box scrolls and goes a moment after the last movement', () => {
    const box = document.createElement('ul')
    expect(box).not.toHaveAttribute('data-scrolling')

    scroll(box)
    expect(box).toHaveAttribute('data-scrolling')
    vi.advanceTimersByTime(SCROLLBAR_STAYS_MS - 1)
    expect(box).toHaveAttribute('data-scrolling')

    // A new movement starts the time again. The first timer must not end the mark early.
    scroll(box)
    vi.advanceTimersByTime(SCROLLBAR_STAYS_MS - 1)
    expect(box).toHaveAttribute('data-scrolling')

    vi.advanceTimersByTime(1)
    expect(box).not.toHaveAttribute('data-scrolling')
  })

  it('belongs to one box: another one keeps its own time', () => {
    const first = document.createElement('ul')
    const second = document.createElement('ul')

    scroll(first)
    vi.advanceTimersByTime(SCROLLBAR_STAYS_MS - 100)
    scroll(second)
    vi.advanceTimersByTime(100)

    expect(first).not.toHaveAttribute('data-scrolling')
    expect(second).toHaveAttribute('data-scrolling')
  })
})
