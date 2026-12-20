import { act, fireEvent, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { logOut, startSession } from '@/api/session'
import type { UserDocument } from '@/api/types'
import { openApp, tokensFor, workingBackend } from '@/test/app'
import { apiError, deferred, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

function aDocument(changes: Partial<UserDocument> = {}): UserDocument {
  return {
    id: changes.filename ?? 'report.pdf',
    filename: 'report.pdf',
    type: 'pdf',
    size_bytes: 1_500_000,
    status: 'ready',
    error_message: null,
    created_at: '2026-12-17T10:00:00Z',
    updated_at: '2026-12-17T10:00:00Z',
    ...changes,
  }
}

function aFile(name: string, content = '%PDF-1.7'): File {
  return new File([content], name)
}

const FIRST_PAGE = '/documents?limit=20'
const isUpload = ({ method, path }: FakeRequest) => method === 'POST' && path === '/documents'
/** A list that fits on one page. */
const onePage = (items: UserDocument[]) => ({ items, next_cursor: null, total: items.length })

/** Answers uploads with `onUpload`, and the list with what `documents` holds at that moment. */
function backendWith(
  documents: UserDocument[],
  onUpload?: (request: FakeRequest) => Response | Promise<Response>,
) {
  return fakeApi((sent) => {
    if (isUpload(sent) && onUpload) return onUpload(sent)
    if (sent.path === FIRST_PAGE) return json(200, onePage(documents))
    return workingBackend(sent)
  })
}

/** Answers the list in pages of two. The cursor is the number of documents before the page. */
function inPages(documents: UserDocument[], sent: FakeRequest, isBroken = () => false): Response {
  if (!sent.path.startsWith('/documents?')) return workingBackend(sent)
  const start = Number(new URLSearchParams(sent.path.split('?')[1]).get('cursor') ?? 0)
  if (start > 0 && isBroken()) return apiError(400, 'odd', 'Odd') // a 500 would be tried again
  const end = start + 2
  return json(200, {
    items: documents.slice(start, end),
    next_cursor: end < documents.length ? String(end) : null,
    total: documents.length,
  })
}

function backendWithPages(documents: UserDocument[], isBroken = () => false) {
  return fakeApi((sent) => inPages(documents, sent, isBroken))
}

/** In the list of the page. The sidebar shows the newest documents as well. */
const inMainList = async (text: string) => within(await mainList()).findByText(text)
const namesIn = async () =>
  within(await mainList())
    .getAllByRole('listitem')
    .map((row) => row.querySelector('p')?.textContent)

const nameOf = (sent: FakeRequest) => ((sent.body as FormData).get('file') as File).name
const mainList = () => screen.findByRole('list', { name: 'Your documents' })
const uploadList = () => screen.findByRole('list', { name: 'Running uploads and problems' })
const picker = () => screen.getByTestId('file-picker')

beforeEach(() => startSession(tokensFor('anna')))

describe('the list of documents', () => {
  it('shows every status, and why a document has failed', async () => {
    backendWith([
      aDocument(),
      aDocument({ filename: 'new.pdf', status: 'queued' }),
      aDocument({ filename: 'busy.pdf', status: 'processing' }),
      aDocument({ filename: 'bad.pdf', status: 'failed', error_message: 'It has a password.' }),
      aDocument({ filename: 'film.mp4', type: 'video', status: 'queued' }),
    ])
    openApp('/documents')

    const rows = within(await mainList()).getAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringMatching(/report\.pdf.*1\.4 MB.*Ready$/),
      expect.stringMatching(/new\.pdf.*Waiting…$/),
      expect.stringMatching(/busy\.pdf.*Processing…$/),
      expect.stringMatching(/bad\.pdf.*It has a password\..*Failed$/),
      expect.stringMatching(/film\.mp4.*Waiting…$/),
    ])
    expect(screen.getByRole('button', { name: 'My Documents (5)' })).toBeVisible()
  })

  it('tells new users what to do', async () => {
    backendWith([])
    openApp('/documents')
    expect(await screen.findByText('You have no documents yet')).toBeVisible()
  })

  it('offers another try if the list cannot be loaded', async () => {
    let isBroken = true
    fakeApi((sent) =>
      isBroken && sent.path === FIRST_PAGE ? apiError(400, 'odd', 'Odd') : workingBackend(sent),
    )
    const user = openApp('/documents')
    expect(await screen.findByRole('alert')).toHaveTextContent('Odd')

    isBroken = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))

    expect(await screen.findByText('You have no documents yet')).toBeVisible()
  })

  it('shows them in the sidebar too, in a list that scrolls, with a way to this page', async () => {
    backendWith([1, 2, 3, 4, 5, 6].map((number) => aDocument({ filename: `${number}.pdf` })))
    openApp('/documents')
    await mainList()

    const sidebar = within(screen.getByRole('navigation', { name: 'Main' }))
    // All six are there. Three are seen at a time: see src/layout/sidebar.test.tsx.
    expect(
      within(sidebar.getByRole('list', { name: 'My documents' })).getAllByRole('listitem'),
    ).toHaveLength(6)
    expect(sidebar.getByRole('link', { name: /See all documents/ })).toBeVisible()
  })
})

describe('more documents than one page', () => {
  const five = ['e', 'd', 'c', 'b', 'a'].map((name) => aDocument({ filename: `${name}.pdf` }))

  it('loads the next page on request, until there is none', async () => {
    const requests = backendWithPages(five)
    const user = openApp('/documents')
    expect(await namesIn()).toEqual(['e.pdf', 'd.pdf'])
    // The number of all documents, not of those that are loaded.
    expect(screen.getByRole('button', { name: 'My Documents (5)' })).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await inMainList('b.pdf')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await inMainList('a.pdf')).toBeVisible()

    expect(await namesIn()).toEqual(['e.pdf', 'd.pdf', 'c.pdf', 'b.pdf', 'a.pdf'])
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
    expect(
      requests.map(({ path }) => path).filter((path) => path.startsWith('/documents')),
    ).toEqual([
      '/documents?limit=20',
      '/documents?limit=20&cursor=2',
      '/documents?limit=20&cursor=4',
    ])
  })

  it('offers no button if everything fits on one page', async () => {
    backendWith(five)
    openApp('/documents')
    expect(await namesIn()).toHaveLength(5)
    expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
  })

  it('keeps the list and the button if the next page cannot be loaded', async () => {
    let isBroken = true
    backendWithPages(five, () => isBroken)
    const user = openApp('/documents')
    await mainList()

    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'More documents could not be loaded.',
    )
    expect(await namesIn()).toEqual(['e.pdf', 'd.pdf'])

    isBroken = false
    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await inMainList('c.pdf')).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows a new upload once, at the top, and counts it', async () => {
    const documents = [...five]
    const requests = fakeApi((sent) => {
      if (!isUpload(sent)) return inPages(documents, sent)
      const document = aDocument({ filename: nameOf(sent) })
      documents.unshift(document)
      return json(201, document)
    })
    const user = openApp('/documents')
    await user.click(await screen.findByRole('button', { name: 'Load more' }))
    expect(await inMainList('b.pdf')).toBeVisible()

    await user.upload(picker(), [aFile('new.pdf')])
    expect(await screen.findByText('new.pdf was uploaded.')).toBeInTheDocument()

    expect(await screen.findByRole('button', { name: 'My Documents (6)' })).toBeVisible()
    // Both loaded pages were asked for again. Each document is still there exactly once.
    expect(await namesIn()).toEqual(['new.pdf', 'e.pdf', 'd.pdf', 'c.pdf'])
    expect(requests.filter(isUpload)).toHaveLength(1)
  })
})

describe('live status', () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
  afterEach(() => vi.useRealTimers())
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  const countLists = (requests: FakeRequest[]) =>
    requests.filter(({ path }) => path.startsWith('/documents?')).length

  it.each(['pdf', 'image', 'video'] as const)(
    'asks for news until the %s is ready',
    async (type) => {
      const documents = [aDocument({ type, status: 'processing' })]
      const requests = backendWith(documents)
      openApp('/documents')
      expect(await mainList()).toHaveTextContent('Processing…')

      documents[0] = aDocument({ type })
      await wait(2_100)
      expect(await mainList()).toHaveTextContent('Ready')

      const before = countLists(requests)
      await wait(20_000)
      expect(countLists(requests)).toBe(before)
    },
  )

  it.each([
    [503, 'rate_limit_unavailable'],
    [429, 'rate_limited'],
  ])(
    'asks less often after a refusal (%i), and at the old pace when it works again',
    async (...refusal) => {
      let isRefusing = false
      const processing = [aDocument({ status: 'processing' })]
      const requests = fakeApi((sent) => {
        if (sent.path !== FIRST_PAGE) return workingBackend(sent)
        return isRefusing ? apiError(...refusal) : json(200, onePage(processing))
      })
      openApp('/documents')
      expect(await mainList()).toHaveTextContent('Processing…')

      isRefusing = true
      await wait(2_100) // the next question is refused
      const refused = countLists(requests)
      await wait(12_000) // six questions at the usual pace
      expect(countLists(requests)).toBe(refused)
      expect(await mainList()).toHaveTextContent('Processing…') // the list stays on the screen

      isRefusing = false
      await wait(3_500) // 15 seconds after the refusal
      expect(countLists(requests)).toBe(refused + 1)
      await wait(2_100)
      expect(countLists(requests)).toBe(refused + 2)
    },
  )
})

describe('live status on more than one page', () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
  afterEach(() => vi.useRealTimers())
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  const countLists = (requests: FakeRequest[]) =>
    requests.filter(({ path }) => path.startsWith('/documents?')).length

  it('follows a document on a later page, with as many requests per minute as for one page', async () => {
    const documents = ['d', 'c', 'b', 'a'].map((name) => aDocument({ filename: `${name}.pdf` }))
    documents[3] = aDocument({ filename: 'a.pdf', status: 'processing' })
    const requests = backendWithPages(documents)
    const user = openApp('/documents')
    await mainList()
    expect(countLists(requests)).toBe(1) // nothing on the first page is in progress

    await user.click(screen.getByRole('button', { name: 'Load more' }))
    expect(await mainList()).toHaveTextContent('Processing…')
    const loaded = countLists(requests)

    await wait(2_100) // with one page, this would be the time for news
    expect(countLists(requests)).toBe(loaded)
    documents[3] = aDocument({ filename: 'a.pdf' })
    await wait(2_000) // two pages: every four seconds, one request for each
    expect(countLists(requests)).toBe(loaded + 2)
    expect(await mainList()).toHaveTextContent('Ready')
    expect(await mainList()).not.toHaveTextContent('Processing…')

    await wait(20_000) // nothing is in progress any more
    expect(countLists(requests)).toBe(loaded + 2)
  })
})

describe('upload', () => {
  it('sends the files one after the other and shows each document at once', async () => {
    const documents: UserDocument[] = []
    const first = deferred<Response>()
    const uploaded: string[] = []
    backendWith(documents, (sent) => {
      uploaded.push(nameOf(sent))
      const document = aDocument({ filename: nameOf(sent), status: 'queued' })
      documents.unshift(document)
      return uploaded.length === 1 ? first.promise : json(201, document)
    })
    const user = openApp('/documents')
    await screen.findByText('You have no documents yet')

    await user.upload(picker(), [aFile('a.pdf'), aFile('b.pdf')])
    const rows = within(await uploadList()).getAllByRole('listitem')
    expect(rows.map((row) => row.textContent)).toEqual([
      'a.pdfUploading…',
      'b.pdfWaiting for its turn…',
    ])
    expect(uploaded).toEqual(['a.pdf'])

    first.resolve(json(201, documents[0]))
    expect(await screen.findByText('b.pdf was uploaded.')).toBeInTheDocument()
    expect(uploaded).toEqual(['a.pdf', 'b.pdf'])
    expect(within(await mainList()).getAllByRole('listitem')).toHaveLength(2)
    expect(
      screen.queryByRole('list', { name: 'Running uploads and problems' }),
    ).not.toBeInTheDocument()
  })

  it('refuses wrong files before sending them', async () => {
    const requests = backendWith([])
    const user = openApp('/documents')
    await screen.findByText('You have no documents yet')
    const huge = aFile('huge.pdf')
    Object.defineProperty(huge, 'size', { value: 20 * 1024 * 1024 + 1 })

    await user.upload(picker(), [aFile('film.avi'), aFile('empty.pdf', ''), huge])

    const list = await uploadList()
    expect(list).toHaveTextContent('Only PDF, PNG, JPG and MP4 files are supported.')
    expect(list).toHaveTextContent('The file is empty.')
    expect(list).toHaveTextContent('The file is larger than 20 MB.')
    expect(requests.filter(({ method }) => method === 'POST')).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Remove the message about film.avi' }))
    expect(screen.queryByText('film.avi')).not.toBeInTheDocument()
  })

  it('says if the user already has the file, and continues after a problem', async () => {
    backendWith([aDocument()], (sent) =>
      nameOf(sent) === 'bad.pdf'
        ? apiError(415, 'unsupported_file_type', 'Only PDF, PNG, JPG and MP4')
        : json(200, aDocument()),
    )
    const user = openApp('/documents')
    await mainList()

    await user.upload(picker(), [aFile('bad.pdf'), aFile('copy.pdf')])

    expect(await screen.findAllByText('You already have this file, as “report.pdf”.')).toHaveLength(
      2, // one to see, one for screen readers
    )
    expect(await uploadList()).toHaveTextContent('This is not a real PDF, PNG, JPG or MP4 file.')
    expect(within(await mainList()).getAllByRole('listitem')).toHaveLength(1)
  })

  it('says why if the user has as many documents as one user may have', async () => {
    const requests = backendWith([aDocument()], () =>
      apiError(409, 'document_limit_reached', 'You have reached the limit of 50 documents.'),
    )
    const user = openApp('/documents')
    await mainList()

    await user.upload(picker(), [aFile('one-too-many.pdf')])

    expect(await uploadList()).toHaveTextContent(
      'one-too-many.pdfYou have reached the limit of 50 documents.',
    )
    expect(within(await mainList()).getAllByRole('listitem')).toHaveLength(1)
    expect(requests.filter(isUpload)).toHaveLength(1) // it is not tried again by itself
  })

  it('takes files that are dropped anywhere, but no other things', async () => {
    const requests = backendWith([], () => json(201, aDocument()))
    openApp('/documents')
    await screen.findByText('You have no documents yet')

    const text = { types: ['text/plain'], files: [] }
    expect(fireEvent.dragOver(document.body, { dataTransfer: text })).toBe(true) // not ours

    const files = { types: ['Files'], files: [aFile('Photo.JPEG')] }
    expect(fireEvent.dragOver(document.body, { dataTransfer: files })).toBe(false)
    expect(screen.getByText('Drop your files now')).toBeVisible()
    expect(fireEvent.drop(document.body, { dataTransfer: files })).toBe(false)

    expect(await screen.findByText('Photo.JPEG was uploaded.')).toBeInTheDocument()
    expect(requests.filter(({ method }) => method === 'POST')).toHaveLength(1)
  })

  it('never uploads a waiting file into the account of the next user', async () => {
    const requests = backendWith([], () => new Promise(() => {}))
    const user = openApp('/documents')
    await screen.findByText('You have no documents yet')
    await user.upload(picker(), [aFile('a.pdf'), aFile('b.pdf')])
    await uploadList()

    act(() => logOut())
    act(() => startSession(tokensFor('ben')))
    await screen.findByRole('button', { name: 'ben Muster' })
    await screen.findByText('You have no documents yet')

    const uploads = requests.filter(({ method }) => method === 'POST')
    expect(uploads.map((sent) => [sent.token, nameOf(sent)])).toEqual([['anna', 'a.pdf']])
  })
})

it('closes the menu of small screens after a click', async () => {
  backendWith([])
  const user = openApp('/documents')
  await user.click(await screen.findByRole('button', { name: 'Open the menu' }))
  const menu = screen.getByRole('dialog', { name: 'Menu' })

  await user.click(within(menu).getByRole('link', { name: 'Documents' }))

  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})
