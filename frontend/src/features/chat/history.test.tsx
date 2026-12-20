import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { startSession } from '@/api/session'
import type { ChatSource, SavedChat, SavedMessage } from '@/api/types'
import { openApp, tokensFor, workingBackend } from '@/test/app'
import { apiError, deferred, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

const SOURCE: ChatSource = {
  number: 1,
  document_id: 'd',
  chunk_id: 'c',
  filename: 'handbook.pdf',
  type: 'pdf',
  page: 3,
  start_seconds: null,
  end_seconds: null,
}

function aChat(id: string, title = `Title of ${id}`): SavedChat {
  return { id, title, created_at: '2026-01-05T10:00:00Z', updated_at: '2026-01-05T10:00:00Z' }
}

function messagesOf(...names: string[]): SavedMessage[] {
  return names.flatMap((name) => {
    const common = { created_at: '2026-01-05T10:00:00Z', refused: false }
    return [
      { ...common, id: `${name}-q`, role: 'user', content: `Question ${name}?`, sources: [] },
      {
        ...common,
        id: `${name}-a`,
        role: 'assistant',
        content: `Answer ${name} [1].`,
        sources: [SOURCE],
        model: 'gpt-6-luna',
      },
    ] satisfies SavedMessage[]
  })
}

function doneEvent(chatId: string, messageId: string): Response {
  const done = {
    session_id: chatId,
    message_id: messageId,
    refused: false,
    sources: [SOURCE],
    cost_usd: '0.0003',
    cost_is_estimate: false,
  }
  return new Response(
    `event: text\ndata: {"text":"A new answer [1]."}\n\nevent: done\ndata: ${JSON.stringify(done)}\n\n`,
  )
}

type Answers = Record<string, (sent: FakeRequest) => Response | Promise<Response>>

/**
 * Answers by the start of the path. The longest one that fits wins.
 *
 * "/chat" stands for a question. The list of models and the offer of the agent have the
 * same start, so they get their own lines: otherwise they would take the answer that a
 * test has prepared for the question.
 */
function backendWith(given: Answers) {
  const answers: Answers = {
    '/chat/models': workingBackend,
    '/chat/agent': workingBackend,
    ...given,
  }
  return fakeApi((sent) => {
    const path = Object.keys(answers)
      .filter((start) => sent.path.startsWith(start))
      .sort((a, b) => b.length - a.length)[0]
    return path ? (answers[path]?.(sent) ?? workingBackend(sent)) : workingBackend(sent)
  })
}

const cursorIn = ({ path }: FakeRequest) => new URLSearchParams(path.split('?')[1]).get('cursor')
const pathsIn = (requests: FakeRequest[], start: string) =>
  requests.filter(({ path }) => path.startsWith(start)).map(({ path }) => path)
const sidebar = () => within(screen.getByRole('navigation', { name: 'Main' }))
const title = (name: string | RegExp) => screen.findByRole('heading', { level: 1, name })
const input = () => screen.findByRole('textbox', { name: 'Ask a question' })

beforeEach(() => startSession(tokensFor('anna')))

describe('a saved chat', () => {
  it('is there again after a reload, with its citations', async () => {
    backendWith({
      '/chat/sessions?': () => json(200, { items: [aChat('one')], next_cursor: null }),
      '/chat/sessions/one': () =>
        json(200, { ...aChat('one'), messages: messagesOf('A', 'B'), next_cursor: null }),
    })
    const user = openApp('/chats/one')

    expect(await title('Title of one')).toBeVisible()
    await waitFor(() => expect(document.title).toBe('Title of one – DocuMind'))
    const [first] = screen.getAllByText(/^Answer [AB]/)
    expect(first).toHaveTextContent('Answer A [1].')
    expect(screen.getAllByText(/2026/)).not.toHaveLength(0)
    expect(screen.queryByText(/Cost|\$/)).not.toBeInTheDocument() // the API does not tell it
    expect(screen.getAllByText('gpt-6-luna')).toHaveLength(2) // but it tells who answered
    expect(sidebar().getByRole('link', { name: 'Title of one' })).toHaveAttribute(
      'aria-current',
      'page',
    )

    await user.click(within(first as HTMLElement).getByRole('button', { name: /^Source 1/ }))
    const panel = await screen.findByRole('dialog', { name: 'Sources & Citations' })
    expect(panel).toHaveTextContent('For: Question A?')
    expect(panel).toHaveTextContent('handbook.pdfPage 3')
  })

  it('says which sources belong to a deleted document, and loads nothing of them', async () => {
    const image: ChatSource = { ...SOURCE, number: 2, document_id: 'gone', filename: 'sign.png' }
    const sources = [SOURCE, { ...image, type: 'image' as const, page: null }]
    const [question, answer] = messagesOf('A')
    const requests = backendWith({
      '/chat/sessions/one': () =>
        json(200, {
          ...aChat('one'),
          messages: [question, { ...answer, sources, deleted_documents: ['gone'] }],
          next_cursor: null,
        }),
    })
    const user = openApp('/chats/one')

    await user.click(await screen.findByRole('button', { name: /^Source 2/ }))

    const panel = within(await screen.findByRole('dialog', { name: 'Sources & Citations' }))
    const [kept, deleted] = panel.getAllByRole('listitem')
    expect(kept).toHaveTextContent(/^1handbook\.pdfPage 3$/)
    // The name stays: the answer is a record of what was used. The file is not asked for.
    expect(deleted).toHaveTextContent(/^2sign\.pngThis document was deleted\.$/)
    expect(pathsIn(requests, '/documents/')).toEqual([])
  })

  it('says that a document was deleted if the server no longer has its preview', async () => {
    const image = { ...SOURCE, document_id: 'gone', filename: 'sign.png', type: 'image' as const }
    const [question, answer] = messagesOf('A')
    backendWith({
      // As a server from before deletions existed, or a deletion in another tab a moment ago.
      '/chat/sessions/one': () =>
        json(200, {
          ...aChat('one'),
          messages: [question, { ...answer, sources: [{ ...image, page: null }] }],
          next_cursor: null,
        }),
      '/documents/gone/thumbnail': () => apiError(404, 'document_not_found', 'Document not found'),
    })
    const user = openApp('/chats/one')

    // The citation in the text and the chip below it both open the source.
    await user.click(
      (await screen.findAllByRole('button', { name: /^Source 1/ }))[0] as HTMLElement,
    )

    const panel = within(await screen.findByRole('dialog', { name: 'Sources & Citations' }))
    expect(await panel.findByText('This document was deleted.')).toBeVisible()
  })

  it('shows earlier questions on request, above the others', async () => {
    const requests = backendWith({
      '/chat/sessions/one': (sent) =>
        cursorIn(sent) === 'B-q'
          ? json(200, { ...aChat('one'), messages: messagesOf('A'), next_cursor: null })
          : json(200, { ...aChat('one'), messages: messagesOf('B', 'C'), next_cursor: 'B-q' }),
    })
    const user = openApp('/chats/one')
    await user.click(await screen.findByRole('button', { name: 'Show earlier questions' }))

    await screen.findByText('Question A?')
    expect(screen.getAllByText(/^Question [ABC]/).map((e) => e.textContent)).toEqual([
      'Question A?',
      'Question B?',
      'Question C?',
    ])
    expect(screen.queryByRole('button', { name: /earlier/ })).not.toBeInTheDocument()
    expect(pathsIn(requests, '/chat/sessions/one')).toHaveLength(2)
  })

  it('can be continued, and shows the new answer only once', async () => {
    let messages = messagesOf('A')
    const requests = backendWith({
      '/chat/sessions/one': () => json(200, { ...aChat('one'), messages, next_cursor: null }),
      '/chat/sessions/two': () =>
        json(200, { ...aChat('two'), messages: messagesOf('Z'), next_cursor: null }),
      '/chat/sessions?': () =>
        json(200, { items: [aChat('one'), aChat('two')], next_cursor: null }),
      '/chat': () => {
        messages = messagesOf('A', 'B')
        return doneEvent('one', 'B-a')
      },
    })
    const user = openApp('/chats/one')
    await screen.findByText('Question A?')
    await user.type(await input(), 'Question B?{Enter}')
    await screen.findByText('The answer is complete.')
    expect(requests.find(({ method }) => method === 'POST')?.body).toEqual({
      question: 'Question B?',
      session_id: 'one',
      model: 'default',
    })

    // The window gets the focus again: the saved chat is loaded with the new answer in it.
    window.dispatchEvent(new Event('visibilitychange'))
    await waitFor(() => expect(pathsIn(requests, '/chat/sessions/one')).toHaveLength(2))
    expect(await screen.findAllByText('Question B?')).toHaveLength(1)
    expect(screen.getByText('$0.0003')).toBeVisible()

    await user.click(sidebar().getByRole('link', { name: 'Title of two' }))
    expect(await screen.findByText('Question Z?')).toBeVisible()
    expect(screen.queryByText('Question A?')).not.toBeInTheDocument()
    await user.click(sidebar().getByRole('link', { name: 'Title of one' }))
    expect(await screen.findByText('Question B?')).toBeVisible()
  })

  it.each([
    [404, 'chat_not_found'],
    [422, 'validation_error'],
  ])('that does not exist (%i) offers no input', async (status, code) => {
    const requests = backendWith({ '/chat/sessions/x': () => apiError(status, code) })
    const user = openApp('/chats/x')

    expect(await screen.findByText('This chat does not exist')).toBeVisible()
    expect(screen.queryByRole('textbox')).not.toBeInTheDocument()
    expect(pathsIn(requests, '/chat/sessions/x')).toHaveLength(1)

    await user.click(screen.getByRole('button', { name: 'New Chat' }))
    expect(await title('New Chat')).toBeVisible()
    expect(await input()).toHaveFocus()
  })

  it('can be loaded again after a problem', async () => {
    let isBroken = true
    backendWith({
      '/chat/sessions/one': () =>
        isBroken
          ? apiError(400, 'odd', 'Something is odd')
          : json(200, { ...aChat('one'), messages: messagesOf('A'), next_cursor: null }),
    })
    const user = openApp('/chats/one')
    expect(await screen.findByRole('alert')).toHaveTextContent('Something is odd')
    isBroken = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('Question A?')).toBeVisible()
  })
})

describe('a new chat', () => {
  it('gets its address and its place in the history with the first answer', async () => {
    let items: SavedChat[] = []
    const requests = backendWith({
      '/chat/sessions?': () => json(200, { items, next_cursor: null }),
      '/chat': () => {
        items = [aChat('one', 'Why?')]
        return doneEvent('one', 'm')
      },
    })
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')

    const row = await sidebar().findByRole('link', { name: 'Why?' })
    expect(row).toHaveAttribute('aria-current', 'page')
    expect(screen.getByText('$0.0003')).toBeVisible()
    expect(await input()).toHaveFocus() // the page was not built again
    expect(pathsIn(requests, '/chat/sessions/')).toEqual([]) // we have all of it already

    // Other pages lead back to it, until there is a new one.
    await user.click(sidebar().getByRole('link', { name: 'Documents' }))
    await user.click(sidebar().getByRole('link', { name: 'Chat' }))
    expect(await title('Why?')).toBeVisible()
    await user.click(sidebar().getByRole('button', { name: 'New Chat' }))
    expect(await title('New Chat')).toBeVisible()
    expect(sidebar().getByRole('link', { name: 'Why?' })).not.toHaveAttribute('aria-current')
    expect(pathsIn(requests, '/chat/sessions/')).toEqual([])
  })

  it('goes on while the user reads another one, which has to wait', async () => {
    const answer = deferred<Response>()
    const requests = backendWith({
      '/chat/sessions?': () => json(200, { items: [aChat('old')], next_cursor: null }),
      '/chat/sessions/old': () =>
        json(200, { ...aChat('old'), messages: messagesOf('A'), next_cursor: null }),
      '/chat': () => answer.promise,
    })
    const user = openApp('/')
    await user.type(await input(), 'Why?{Enter}')
    await user.click(await sidebar().findByRole('link', { name: 'Title of old' }))
    await screen.findByText('Question A?')

    expect(screen.queryByText('Why?')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Stop the answer' })).not.toBeInTheDocument()
    expect(screen.getByText(/^Wait until the answer in your other chat/)).toBeVisible()
    await user.type(await input(), 'Now?{Enter}')
    expect(requests.filter(({ method }) => method === 'POST')).toHaveLength(1)

    await user.click(sidebar().getByRole('link', { name: 'Chat' }))
    expect(await screen.findByRole('button', { name: 'Stop the answer' })).toBeVisible()
    answer.resolve(doneEvent('new', 'm'))
    expect(await screen.findByText(/^A new answer/)).toBeVisible()
    expect(await input()).toHaveValue('Now?')
  })
})

describe('the list of chats', () => {
  const PAGES: Record<string, object> = {
    first: { items: ['1', '2', '3', '4', '5', '6'].map((id) => aChat(id)), next_cursor: 'next' },
    next: { items: [aChat('7', `${'word '.repeat(39)}abcde`)], next_cursor: null },
  }

  it('shows the newest in the sidebar, and all of them page by page', async () => {
    const requests = backendWith({
      '/chat/sessions?': (sent) => json(200, PAGES[cursorIn(sent) ?? 'first']),
    })
    const user = openApp('/')
    expect(await screen.findByRole('link', { name: 'Title of 5' })).toBeVisible()
    // The sidebar has all loaded chats in a list that scrolls: see src/layout/sidebar.test.tsx.
    expect(sidebar().getByRole('link', { name: 'Title of 6' })).toBeVisible()

    await user.click(sidebar().getByRole('link', { name: 'See all chats →' }))
    const list = within(await screen.findByRole('list', { name: 'Your chats' }))
    expect(list.getAllByRole('link')).toHaveLength(6)
    expect(list.getByRole('link', { name: /^Title of 6/ })).toHaveAttribute('href', '/chats/6')

    await user.click(screen.getByRole('button', { name: 'Show more chats' }))
    const long = await list.findByRole('link', { name: /^word/ })
    expect(long).toHaveTextContent(/word…Last answer: .*2026/)
    expect(list.getAllByRole('link')).toHaveLength(7)
    expect(screen.queryByRole('button', { name: 'Show more chats' })).not.toBeInTheDocument()
    expect(pathsIn(requests, '/chat/sessions?')).toEqual([
      '/chat/sessions?limit=20',
      '/chat/sessions?limit=20&cursor=next',
    ])
  })

  it('keeps what it has if the next page cannot be loaded', async () => {
    let isBroken = true
    backendWith({
      '/chat/sessions?': (sent) =>
        cursorIn(sent) && isBroken
          ? apiError(400, 'odd')
          : json(200, PAGES[cursorIn(sent) ?? 'first']),
    })
    const user = openApp('/chats')
    const more = await screen.findByRole('button', { name: 'Show more chats' })
    await user.click(more)
    expect(await screen.findByRole('alert')).toHaveTextContent('More chats could not be loaded.')
    const list = within(screen.getByRole('list', { name: 'Your chats' }))
    expect(list.getAllByRole('link')).toHaveLength(6)

    isBroken = false
    await user.click(more)
    await waitFor(() => expect(list.getAllByRole('link')).toHaveLength(7))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
