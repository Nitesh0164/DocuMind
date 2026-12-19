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

/** Answers uploads with `onUpload`, and the list with what `documents` holds at that moment. */
function backendWith(
  documents: UserDocument[],
  onUpload?: (request: FakeRequest) => Response | Promise<Response>,
) {
  return fakeApi((sent) => {
    if (sent.path !== '/documents') return workingBackend(sent)
    if (sent.method === 'POST' && onUpload) return onUpload(sent)
    return json(200, { items: documents })
  })
}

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
      isBroken && sent.path === '/documents' ? apiError(400, 'odd', 'Odd') : workingBackend(sent),
    )
    const user = openApp('/documents')
    expect(await screen.findByRole('alert')).toHaveTextContent('Odd')

    isBroken = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))

    expect(await screen.findByText('You have no documents yet')).toBeVisible()
  })

  it('shows only a few in the sidebar, with a way to the others', async () => {
    backendWith([1, 2, 3, 4, 5, 6].map((number) => aDocument({ filename: `${number}.pdf` })))
    openApp('/documents')
    await mainList()

    const sidebar = within(screen.getByRole('navigation', { name: 'Main' }))
    expect(sidebar.getAllByRole('listitem')).toHaveLength(5)
    expect(sidebar.getByRole('link', { name: /See all documents/ })).toBeVisible()
  })
})

describe('live status', () => {
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
  afterEach(() => vi.useRealTimers())
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
  const countLists = (requests: FakeRequest[]) =>
    requests.filter(({ path, method }) => path === '/documents' && method === 'GET').length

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
        if (sent.path !== '/documents') return workingBackend(sent)
        return isRefusing ? apiError(...refusal) : json(200, { items: processing })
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
