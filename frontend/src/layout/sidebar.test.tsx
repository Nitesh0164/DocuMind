import { fireEvent, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { startSession } from '@/api/session'
import type { SavedChat, UserDocument } from '@/api/types'
import { openApp, tokensFor, workingBackend } from '@/test/app'
import { apiError, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

// jsdom draws nothing, so these tests cannot measure a height or see a scrollbar. They check
// what is in the lists and which rules they carry. The real browser check is in NOTES.md.
//
// The layout in short: the sidebar is a column as high as the window. Everything keeps its
// height. Only the list of chats takes the room that is left, down to the bottom, and
// scrolls. My Documents shows three rows.

function documents(count: number): UserDocument[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `d${index + 1}`,
    filename: `file-${index + 1}.pdf`,
    type: 'pdf',
    size_bytes: 1000,
    status: 'ready',
    error_message: null,
    created_at: '2026-12-17T10:00:00Z',
    updated_at: '2026-12-17T10:00:00Z',
  }))
}

function chats(count: number): SavedChat[] {
  return Array.from({ length: count }, (_, index) => ({
    id: `c${index + 1}`,
    title: `Chat ${index + 1}`,
    created_at: '2026-12-17T10:00:00Z',
    updated_at: '2026-12-17T10:00:00Z',
  }))
}

interface Data {
  documents?: UserDocument[]
  chats?: SavedChat[]
  /** Rows on one page of the server. The cursor is the number of rows before the page. */
  pageSize?: number
  /** True: every page after the first one fails. */
  isBroken?: () => boolean
}

function backend({ documents: files = [], chats: talks = [], pageSize = 20, isBroken }: Data) {
  const page = (rows: unknown[], sent: FakeRequest, withTotal: boolean) => {
    const start = Number(new URLSearchParams(sent.path.split('?')[1]).get('cursor') ?? 0)
    if (start > 0 && isBroken?.()) return apiError(400, 'odd', 'Odd') // a 500 would be retried
    const end = start + pageSize
    return json(200, {
      items: rows.slice(start, end),
      next_cursor: end < rows.length ? String(end) : null,
      ...(withTotal ? { total: rows.length } : {}),
    })
  }
  return fakeApi((sent) => {
    if (sent.path.startsWith('/documents?')) return page(files, sent, true)
    if (sent.path.startsWith('/chat/sessions?')) return page(talks, sent, false)
    return workingBackend(sent)
  })
}

const sidebar = () => within(screen.getByRole('navigation', { name: 'Main' }))
/** The sidebar is drawn when the server has said who the user is. So this waits for it. */
const listNamed = async (name: string) =>
  within(await screen.findByRole('navigation', { name: 'Main' })).findByRole('list', { name })
const documentList = () => listNamed('My documents')
const chatList = () => listNamed('Chat history')
const namesIn = (list: HTMLElement) =>
  within(list)
    .queryAllByRole('listitem')
    .map((row) => row.querySelector('p, a')?.textContent)
const pathsOf = (requests: FakeRequest[], start: string) =>
  requests.map(({ path }) => path).filter((path) => path.startsWith(start))

beforeEach(() => startSession(tokensFor('anna')))

describe('my documents in the sidebar', () => {
  it('has every loaded document in a list that shows three rows and scrolls', async () => {
    backend({ documents: documents(7) })
    openApp('/')

    const list = await documentList()
    await within(list).findByText('file-7.pdf')
    expect(namesIn(list)).toEqual([1, 2, 3, 4, 5, 6, 7].map((number) => `file-${number}.pdf`))
    // Three rows of 56 px and two gaps of 4 px. What is higher scrolls inside the list.
    expect(list).toHaveClass('max-h-[176px]', 'overflow-y-auto', 'scrollbar-slim')
    // Without it the rows get lower and five of them are seen. Found in a real browser.
    expect(list).toHaveClass('*:shrink-0')
    // Its rows cannot be focused, so the list can: then the keyboard scrolls it.
    expect(list).toHaveAttribute('tabindex', '0')
    expect(sidebar().getByRole('button', { name: 'My Documents (7)' })).toBeVisible()
    expect(sidebar().getByRole('link', { name: 'See all documents →' })).toHaveAttribute(
      'href',
      '/documents',
    )
  })

  it('needs no scrolling and no link for three documents', async () => {
    backend({ documents: documents(3) })
    openApp('/')

    const list = await documentList()
    await within(list).findByText('file-3.pdf')
    expect(namesIn(list)).toHaveLength(3)
    expect(list).not.toHaveAttribute('tabindex') // nothing to scroll, so no stop for the Tab key
    expect(sidebar().queryByRole('link', { name: /See all documents/ })).not.toBeInTheDocument()
    expect(sidebar().queryByRole('button', { name: /Load more/ })).not.toBeInTheDocument()
  })

  it('loads the next page of the server from the end of the list', async () => {
    const requests = backend({ documents: documents(5), pageSize: 2 })
    const user = openApp('/')
    const list = await documentList()
    await within(list).findByText('file-2.pdf')
    expect(namesIn(list)).toEqual(['file-1.pdf', 'file-2.pdf', undefined]) // and the button

    await user.click(within(list).getByRole('button', { name: 'Load more documents' }))
    await within(list).findByText('file-4.pdf')
    await user.click(within(list).getByRole('button', { name: 'Load more documents' }))
    await within(list).findByText('file-5.pdf')

    expect(namesIn(list)).toEqual([1, 2, 3, 4, 5].map((number) => `file-${number}.pdf`))
    expect(within(list).queryByRole('button')).not.toBeInTheDocument() // nothing is left
    expect(sidebar().getByRole('button', { name: 'My Documents (5)' })).toBeVisible()
    expect(pathsOf(requests, '/documents?')).toEqual([
      '/documents?limit=20',
      '/documents?limit=20&cursor=2',
      '/documents?limit=20&cursor=4',
    ])
  })

  it('keeps the rows and offers another try if the next page cannot be loaded', async () => {
    let isBroken = true
    backend({ documents: documents(3), pageSize: 2, isBroken: () => isBroken })
    const user = openApp('/')
    const list = await documentList()
    await within(list).findByText('file-2.pdf')

    await user.click(within(list).getByRole('button', { name: 'Load more documents' }))
    const again = await within(list).findByRole('button', { name: 'Not loaded. Try again' })
    expect(namesIn(list).slice(0, 2)).toEqual(['file-1.pdf', 'file-2.pdf'])

    isBroken = false
    await user.click(again)
    expect(await within(list).findByText('file-3.pdf')).toBeVisible()
    expect(within(list).queryByRole('button')).not.toBeInTheDocument()
  })
})

describe('the chat history in the sidebar', () => {
  it('has every loaded chat in a list that fills the room down to the bottom and scrolls', async () => {
    backend({ chats: chats(6) })
    openApp('/')

    const list = await chatList()
    await within(list).findByRole('link', { name: 'Chat 6' })
    expect(namesIn(list)).toEqual([1, 2, 3, 4, 5, 6].map((number) => `Chat ${number}`))
    expect(list).toHaveClass('overflow-y-auto', 'scrollbar-slim', '*:shrink-0')
    // No fixed height and no number of rows: it takes the room that is left.
    expect(list).toHaveClass('flex-1')
    expect(list.className).not.toMatch(/max-h-|(^| )h-/)
    expect(list).not.toHaveClass('shrink-0')
    // Only for a window that is too low for the sidebar: two rows stay, 2 x 37 px and 4 px.
    expect(list).toHaveClass('min-h-[78px]')
    // Its section passes the limited height on. Without this the list would not scroll.
    expect(list.closest('section')).toHaveClass('min-h-0', 'flex-1')
    // The link below must keep its height. In a real browser it was cut off.
    expect(sidebar().getByRole('link', { name: 'See all chats →' })).toHaveClass('shrink-0')
    expect(within(list).getByRole('link', { name: 'Chat 6' })).toHaveAttribute('href', '/chats/c6')
    expect(sidebar().getByRole('link', { name: 'See all chats →' })).toHaveAttribute(
      'href',
      '/chats',
    )
  })

  it('is the same list for one chat: no number of chats changes the layout', async () => {
    backend({ chats: chats(1) })
    openApp('/')

    const list = await chatList()
    await within(list).findByRole('link', { name: 'Chat 1' })
    expect(namesIn(list)).toEqual(['Chat 1'])
    expect(list).toHaveClass('flex-1', 'overflow-y-auto')
    // The way to the page with all chats is the last row of the sidebar, for every number.
    expect(sidebar().getByRole('link', { name: 'See all chats →' })).toBeVisible()
    expect(sidebar().queryByRole('button', { name: /Load more/ })).not.toBeInTheDocument()
  })

  it('has no link to all chats while there is none', async () => {
    backend({ chats: [] })
    openApp('/')

    expect(namesIn(await chatList())).toEqual([])
    expect(await sidebar().findByText('No chats yet.')).toBeVisible()
    expect(sidebar().queryByRole('link', { name: /See all chats/ })).not.toBeInTheDocument()
  })

  it('loads the next page of the server from the end of the list', async () => {
    const requests = backend({ chats: chats(3), pageSize: 2 })
    const user = openApp('/')
    const list = await chatList()
    await within(list).findByRole('link', { name: 'Chat 2' })

    await user.click(within(list).getByRole('button', { name: 'Load more chats' }))

    expect(await within(list).findByRole('link', { name: 'Chat 3' })).toBeVisible()
    expect(within(list).queryByRole('button')).not.toBeInTheDocument()
    expect(pathsOf(requests, '/chat/sessions?')).toEqual([
      '/chat/sessions?limit=20',
      '/chat/sessions?limit=20&cursor=2',
    ])
  })
})

describe('the fourth row', () => {
  it('is reached by scrolling in My Documents, and brings the links to all of them', async () => {
    backend({ documents: documents(4), chats: chats(4) })
    openApp('/')

    const files = await documentList()
    await within(files).findByText('file-4.pdf')
    expect(namesIn(files)).toHaveLength(4)
    expect(files).toHaveAttribute('tabindex', '0') // it scrolls now, so the keyboard reaches it
    const talks = await chatList()
    await within(talks).findByRole('link', { name: 'Chat 4' })
    expect(namesIn(talks)).toHaveLength(4)
    expect(sidebar().getByRole('link', { name: 'See all documents →' })).toBeVisible()
    expect(sidebar().getByRole('link', { name: 'See all chats →' })).toBeVisible()
  })
})

describe('the room in the sidebar', () => {
  it('is given to the chats: everything above them keeps its height', async () => {
    backend({ documents: documents(6), chats: chats(6) })
    openApp('/')
    const list = await chatList()
    await within(list).findByRole('link', { name: 'Chat 6' })

    const nav = screen.getByRole('navigation', { name: 'Main' })
    // The sidebar fills its place and may be lower than its content.
    expect(nav).toHaveClass('flex', 'flex-col', 'min-h-0', 'flex-1')
    // Two parts: all that keeps its height, and the chats.
    const [fixed, history] = [...nav.children]
    expect(nav.children).toHaveLength(2)
    expect(fixed).toHaveClass('shrink-0')
    expect(fixed).toContainElement(sidebar().getByRole('button', { name: 'New Chat' }))
    expect(fixed).toContainElement(sidebar().getByRole('button', { name: 'My Documents (6)' }))
    expect(fixed).toContainElement(await documentList())
    expect(history).toContainElement(list)
    expect(history).not.toHaveClass('shrink-0')
  })
})

describe('the scrollbars of the sidebar', () => {
  it('are marked while a list scrolls, each list for itself', async () => {
    backend({ documents: documents(6), chats: chats(6) })
    openApp('/')
    const files = await documentList()
    const talks = await chatList()
    await within(talks).findByRole('link', { name: 'Chat 6' })
    // At rest there is no mark, and the CSS draws no scrollbar: see index.css.
    expect(files).not.toHaveAttribute('data-scrolling')
    expect(talks).not.toHaveAttribute('data-scrolling')

    fireEvent.scroll(talks)

    expect(talks).toHaveAttribute('data-scrolling')
    expect(files).not.toHaveAttribute('data-scrolling')
    // How the mark goes away again: src/lib/scrolling.test.ts.
  })
})

describe('the headings of the sidebar', () => {
  it('stay where they are, and each one opens and closes its own list', async () => {
    backend({ documents: documents(6), chats: chats(6) })
    const user = openApp('/')
    await within(await documentList()).findByText('file-6.pdf')
    await within(await chatList()).findByRole('link', { name: 'Chat 6' })
    const documentsHeading = sidebar().getByRole('button', { name: 'My Documents (6)' })
    const chatsHeading = sidebar().getByRole('button', { name: 'Chat History' })
    // A heading is not inside the list that scrolls, so it cannot scroll away with it.
    expect(documentsHeading.closest('ul')).toBeNull()
    expect(chatsHeading.closest('ul')).toBeNull()

    await user.click(documentsHeading)
    expect(documentsHeading).toHaveAttribute('aria-expanded', 'false')
    expect(sidebar().queryByRole('list', { name: 'My documents' })).not.toBeInTheDocument()
    expect(sidebar().queryByRole('link', { name: /See all documents/ })).not.toBeInTheDocument()
    // The other list is not touched.
    expect(chatsHeading).toHaveAttribute('aria-expanded', 'true')
    expect(namesIn(await chatList())).toHaveLength(6)

    await user.click(documentsHeading)
    expect(namesIn(await documentList())).toHaveLength(6)

    await user.click(chatsHeading)
    expect(sidebar().queryByRole('list', { name: 'Chat history' })).not.toBeInTheDocument()
    expect(sidebar().queryByRole('link', { name: /See all chats/ })).not.toBeInTheDocument()
    expect(documentsHeading).toBeVisible()
    expect(chatsHeading).toBeVisible()
  })
})
