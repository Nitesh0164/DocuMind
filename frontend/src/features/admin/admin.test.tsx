import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { startSession } from '@/api/session'
import type {
  AdminCleanup,
  AdminCleanups,
  AdminDailyCosts,
  AdminDocument,
  AdminSummary,
  AdminUser,
} from '@/api/types'
import { formatAmount, formatDay, formatStorage } from '@/lib/format'
import { openApp, tokensFor, userNamed, workingBackend } from '@/test/app'
import { apiError, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

const NO_COSTS = {
  recorded_usd: '0',
  estimated_usd: '0',
  model_calls: 0,
  estimated_calls: 0,
  cache_hits: 0,
}

const SUMMARY: AdminSummary = {
  users: 3,
  documents: 5,
  storage_bytes: 3 * 1024 ** 3,
  by_status: [
    { status: 'queued', documents: 1, size_bytes: 30_000 },
    { status: 'processing', documents: 0, size_bytes: 0 },
    { status: 'ready', documents: 3, size_bytes: 2_000_000 },
    { status: 'failed', documents: 1, size_bytes: 200_000 },
  ],
  by_type: [
    { type: 'pdf', documents: 4, size_bytes: 2_200_000 },
    { type: 'image', documents: 1, size_bytes: 30_000 },
    { type: 'video', documents: 0, size_bytes: 0 },
  ],
  costs: {
    recorded_usd: '0.10031200',
    estimated_usd: '0.00500000',
    model_calls: 5,
    estimated_calls: 1,
    cache_hits: 2,
  },
}

/** Thirty days, today first. `busy` says what happened so many days ago. */
function thirtyDays(busy: Record<number, Partial<AdminDailyCosts>> = {}): AdminDailyCosts[] {
  const today = Date.UTC(2026, 11, 19)
  return Array.from({ length: 30 }, (_, back) => ({
    ...NO_COSTS,
    day: new Date(today - back * 86_400_000).toISOString().slice(0, 10),
    ...busy[back],
  }))
}

const DAYS = thirtyDays({
  0: {
    recorded_usd: '0.00010000',
    model_calls: 3,
    estimated_usd: '0.00020000',
    estimated_calls: 1,
  },
  1: { cache_hits: 2 }, // only free answers
  2: { recorded_usd: '0.00040000', model_calls: 1 },
})

function aUser(name: string, changes: Partial<AdminUser> = {}): AdminUser {
  return {
    id: name,
    email: `${name}@example.com`,
    full_name: `${name} Muster`,
    role: 'user',
    is_active: true,
    created_at: '2026-12-17T10:00:00Z',
    documents: 2,
    storage_bytes: 1_500_000,
    recorded_usd: '0.00030002',
    estimated_usd: '0',
    ...changes,
  }
}

function aDocument(id: string, changes: Partial<AdminDocument> = {}): AdminDocument {
  return {
    id,
    owner_id: 'anna',
    owner_email: 'anna@example.com',
    type: 'pdf',
    size_bytes: 1_500_000,
    status: 'ready',
    created_at: '2026-12-17T10:00:00Z',
    ...changes,
  }
}

const NO_CLEANUPS: AdminCleanups = {
  counts: { pending: 0, confirming: 0, verified: 0, failed: 0 },
  items: [],
}

function aCleanup(id: string, changes: Partial<AdminCleanup> = {}): AdminCleanup {
  return {
    document_id: id,
    owner_id: 'owner-1',
    status: 'pending',
    attempts: 0,
    last_error: null,
    created_at: '2026-12-17T10:00:00Z',
    updated_at: '2026-12-17T10:00:00Z',
    next_attempt_at: '2026-12-17T10:05:00Z',
    ...changes,
  }
}

interface Data {
  summary?: AdminSummary
  cleanups?: AdminCleanups
  days?: AdminDailyCosts[]
  users?: AdminUser[]
  documents?: AdminDocument[]
  /** Answers a request itself, or leaves it to the working backend with `undefined`. */
  first?: (sent: FakeRequest) => Response | undefined
}

/** Lists come in pages of two. The cursor is the number of rows before the page. */
function inPages(rows: unknown[], path: string): Response {
  const start = Number(new URLSearchParams(path.split('?')[1]).get('cursor') ?? 0)
  const end = start + 2
  return json(200, {
    items: rows.slice(start, end),
    next_cursor: end < rows.length ? String(end) : null,
    total: rows.length,
  })
}

/** A backend for which the token "admin" belongs to an admin, and every other to a user. */
function backend({
  summary = SUMMARY,
  days = DAYS,
  users = [],
  documents = [],
  cleanups = NO_CLEANUPS,
  first,
}: Data = {}) {
  return fakeApi((sent) => {
    const { path, token } = sent
    const own = first?.(sent)
    if (own) return own
    if (path === '/auth/me') {
      return json(200, { ...userNamed(token ?? ''), role: token === 'admin' ? 'admin' : 'user' })
    }
    if (!path.startsWith('/admin/')) return workingBackend(sent)
    if (token !== 'admin') return apiError(403, 'permission_denied', 'Admin access required')
    if (path === '/admin/summary') return json(200, summary)
    if (path.startsWith('/admin/costs/daily')) return json(200, { days })
    if (path.startsWith('/admin/users?')) return inPages(users, path)
    if (path.startsWith('/admin/documents?')) return inPages(documents, path)
    if (path === '/admin/cleanups') return json(200, cleanups)
    return apiError(404, 'not_found', 'Not found')
  })
}

const adminPaths = (requests: FakeRequest[]) =>
  requests.map(({ path }) => path).filter((path) => path.startsWith('/admin'))
const section = (name: string) => screen.findByRole('region', { name })
/** The text of each cell of each row. The row with the headings of the columns is left out. */
const cellsOf = (table: HTMLElement) =>
  within(table)
    .getAllByRole('row')
    .slice(1)
    .map((row) => [...row.querySelectorAll('th, td')].map((cell) => cell.textContent))

describe('who sees the admin page', () => {
  it('offers no link to a normal user, and sends them away from the address', async () => {
    startSession(tokensFor('anna'))
    const requests = backend()
    openApp('/admin')

    // The start page, and not the admin page.
    expect(await screen.findByRole('link', { name: 'Documents' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Admin' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Admin' })).not.toBeInTheDocument()
    expect(adminPaths(requests)).toEqual([]) // and the server was not even asked
  })

  it('offers the link to an admin, and it opens the page', async () => {
    startSession(tokensFor('admin'))
    backend()
    const user = openApp('/')

    await user.click(await screen.findByRole('link', { name: 'Admin' }))

    expect(await screen.findByRole('heading', { name: 'Admin', level: 1 })).toBeVisible()
    expect(await section('Overview')).toBeVisible()
    await waitFor(() => expect(document.title).toBe('Admin – DocuMind'))
  })

  it('shows what the server says, once, if the role was taken away since the login', async () => {
    startSession(tokensFor('admin'))
    const requests = backend({
      first: ({ path }) =>
        path.startsWith('/admin/')
          ? apiError(403, 'permission_denied', 'Admin access required')
          : undefined,
    })
    openApp('/admin')

    expect(await screen.findByRole('alert')).toHaveTextContent('Admin access required')
    expect(screen.getAllByRole('alert')).toHaveLength(1)
    expect(screen.queryByRole('region', { name: 'Users' })).not.toBeInTheDocument()
    expect(adminPaths(requests)).toEqual(['/admin/summary']) // nothing else was asked for
  })

  it('only ever reads', async () => {
    startSession(tokensFor('admin'))
    const requests = backend({ users: [aUser('anna')], documents: [aDocument('1')] })
    openApp('/admin')
    await screen.findByRole('table', { name: 'All documents' })
    await screen.findByRole('table', { name: 'All users' })

    const sent = requests.filter(({ path }) => path.startsWith('/admin'))
    expect(sent.map(({ path }) => path).sort()).toEqual([
      '/admin/cleanups',
      '/admin/costs/daily?days=30',
      '/admin/documents?limit=10',
      '/admin/summary',
      '/admin/users?limit=10',
    ])
    expect(sent.every(({ method, body }) => method === 'GET' && body === null)).toBe(true)
    // No button that could change an account or a document.
    const main = screen.getByRole('main')
    expect(within(main).queryByRole('button')).not.toBeInTheDocument()
    expect(within(main).queryByRole('textbox')).not.toBeInTheDocument()
  })
})

describe('the numbers', () => {
  it('shows users, documents, storage and the three kinds of costs apart', async () => {
    startSession(tokensFor('admin'))
    backend()
    openApp('/admin')

    const overview = await section('Overview')
    const tiles = [...overview.querySelectorAll('dl > div')].map((tile) => tile.textContent)
    expect(tiles).toEqual([
      expect.stringMatching(/^Users3/),
      expect.stringMatching(/^Documents5/),
      expect.stringMatching(/^Storage used3\.0 GB/),
      expect.stringMatching(/^API cost, recorded\$0\.100312Known exactly, all time, 5 model calls/),
      expect.stringMatching(/^Estimated, not confirmed\$0\.005Upper limit for 1 call\./),
      expect.stringMatching(/^Answers from the cache2Each cost \$0/),
    ])
  })

  it('shows the documents and the storage of each status and each type', async () => {
    startSession(tokensFor('admin'))
    backend()
    openApp('/admin')

    const groups = await section('Documents by status and type')
    const [byStatus, byType] = within(groups).getAllByRole('table')
    expect(cellsOf(byStatus as HTMLElement)).toEqual([
      [expect.stringContaining('Waiting'), '1', '29 KB'],
      [expect.stringContaining('Processing'), '0', '0 KB'],
      [expect.stringContaining('Ready'), '3', '1.9 MB'],
      [expect.stringContaining('Failed'), '1', '195 KB'],
    ])
    expect(cellsOf(byType as HTMLElement)).toEqual([
      ['PDF', '4', '2.1 MB'],
      ['Image', '1', '29 KB'],
      ['Video', '0', '0 KB'],
    ])
  })
})

describe('the costs of the last 30 days', () => {
  it('draws a bar for each day with a recorded cost, the oldest on the left', async () => {
    startSession(tokensFor('admin'))
    backend()
    const user = openApp('/admin')

    const costs = await section('API costs of the last 30 days')
    const chart = await within(costs).findByRole('img')
    expect(chart).toHaveAccessibleName(
      'Recorded cost of each of the last 30 days. The table below has the numbers.',
    )
    const columns = [...chart.children] as HTMLElement[]
    expect(columns).toHaveLength(30)
    expect(columns[0]).toHaveAttribute('data-day', '2026-11-20')
    expect(columns[29]).toHaveAttribute('data-day', '2026-12-19')
    // Three days ago is the highest. Today is a quarter of it. Yesterday only the cache answered.
    const heights = columns.map((column) => (column.firstElementChild as HTMLElement)?.style.height)
    expect(heights.slice(27)).toEqual(['100%', undefined, '25%'])
    expect(heights.slice(0, 27).every((height) => height === undefined)).toBe(true)

    await user.hover(columns[29] as HTMLElement)
    expect(
      within(costs).getByText(
        `${formatDay('2026-12-19')}: $0.0001 recorded · up to $0.0002 estimated · 3 model calls · 0 answers from the cache ($0)`,
      ),
    ).toBeInTheDocument()
    await user.hover(columns[28] as HTMLElement)
    expect(
      within(costs).getByText(
        `${formatDay('2026-12-18')}: $0.00 recorded · up to $0.00 estimated · 0 model calls · 2 answers from the cache ($0)`,
      ),
    ).toBeInTheDocument()
  })

  it('has every number in a table, with estimates and cached answers in their own columns', async () => {
    startSession(tokensFor('admin'))
    backend()
    openApp('/admin')

    const costs = await section('API costs of the last 30 days')
    const table = await within(costs).findByRole('table')
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((heading) => heading.textContent),
    ).toEqual(['Day', 'Recorded', 'Estimated (upper limit)', 'Model calls', 'From the cache ($0)'])
    // Only the days on which something happened, the newest first.
    expect(cellsOf(table)).toEqual([
      [formatDay('2026-12-19'), '$0.0001', '$0.0002', '3', '0'],
      [formatDay('2026-12-18'), '$0.00', '$0.00', '0', '2'],
      [formatDay('2026-12-17'), '$0.0004', '$0.00', '1', '0'],
    ])
  })

  it('draws nothing if no cost was recorded, and says so', async () => {
    startSession(tokensFor('admin'))
    backend({ days: thirtyDays({ 4: { cache_hits: 1 } }) })
    openApp('/admin')

    const costs = await section('API costs of the last 30 days')
    expect(await within(costs).findByText(/No cost was recorded on these days/)).toBeVisible()
    expect(within(costs).queryByRole('img')).not.toBeInTheDocument()
    expect(cellsOf(within(costs).getByRole('table'))).toEqual([
      [formatDay('2026-12-15'), '$0.00', '$0.00', '0', '1'],
    ])
  })

  it('offers another try if the costs cannot be loaded, and keeps the rest of the page', async () => {
    let isBroken = true
    startSession(tokensFor('admin'))
    backend({
      first: ({ path }) =>
        isBroken && path.startsWith('/admin/costs') ? apiError(400, 'odd', 'Odd') : undefined,
    })
    const user = openApp('/admin')

    const costs = await section('API costs of the last 30 days')
    expect(await within(costs).findByRole('alert')).toHaveTextContent('Odd')
    expect(await section('Overview')).toBeVisible()

    isBroken = false
    await user.click(within(costs).getByRole('button', { name: 'Try again' }))
    expect(await within(costs).findByRole('img')).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('the list of users', () => {
  const users = [
    aUser('eve', { role: 'admin', full_name: null, documents: 0, storage_bytes: 0 }),
    aUser('dan', { is_active: false, estimated_usd: '0.00700000', recorded_usd: '0' }),
    aUser('cleo'),
    aUser('ben'),
    aUser('anna'),
  ]

  it('names the role of a demo account', async () => {
    startSession(tokensFor('admin'))
    backend({ users: [aUser('guest', { role: 'demo' })] })
    openApp('/admin')

    const table = await within(await section('Users')).findByRole('table', { name: 'All users' })
    expect(cellsOf(table)[0]?.[1]).toBe('Demo')
  })

  it('shows what each account holds and has cost, and loads more on request', async () => {
    startSession(tokensFor('admin'))
    const requests = backend({ users })
    const user = openApp('/admin')

    const list = await section('Users')
    const table = await within(list).findByRole('table', { name: 'All users' })
    expect(within(list).getByText('2 of 5 shown, the newest first.')).toBeVisible()
    const [eve, dan] = cellsOf(table)
    expect(eve).toEqual([
      'eve@example.com', // no name, so the address stands for it, once
      'Admin',
      expect.any(String),
      '0',
      '0 KB',
      '$0.00030002',
      '$0.00',
    ])
    expect(dan?.slice(0, 2)).toEqual(['dan Musterdan@example.com', 'User · switched off'])
    expect(dan?.slice(3)).toEqual(['2', '1.4 MB', '$0.00', '$0.007'])

    await user.click(within(list).getByRole('button', { name: 'Load more users' }))
    expect(await within(list).findByText('ben@example.com')).toBeVisible()
    await user.click(within(list).getByRole('button', { name: 'Load more users' }))
    expect(await within(list).findByText('anna@example.com')).toBeVisible()

    expect(cellsOf(table).map((cells) => cells[0])).toEqual([
      'eve@example.com',
      'dan Musterdan@example.com',
      'cleo Mustercleo@example.com',
      'ben Musterben@example.com',
      'anna Musteranna@example.com',
    ])
    expect(within(list).getByText('5 of 5 shown, the newest first.')).toBeVisible()
    expect(within(list).queryByRole('button')).not.toBeInTheDocument()
    expect(adminPaths(requests).filter((path) => path.startsWith('/admin/users'))).toEqual([
      '/admin/users?limit=10',
      '/admin/users?limit=10&cursor=2',
      '/admin/users?limit=10&cursor=4',
    ])
  })

  it('keeps the rows and the button if the next page cannot be loaded', async () => {
    let isBroken = true
    startSession(tokensFor('admin'))
    backend({
      users,
      first: ({ path }) =>
        isBroken && path.includes('/admin/users') && path.includes('cursor')
          ? apiError(400, 'odd', 'Odd') // a 500 would be tried again
          : undefined,
    })
    const user = openApp('/admin')
    const list = await section('Users')
    const table = await within(list).findByRole('table')

    await user.click(within(list).getByRole('button', { name: 'Load more users' }))
    expect(await within(list).findByRole('alert')).toHaveTextContent(
      'More users could not be loaded.',
    )
    expect(cellsOf(table)).toHaveLength(2)

    isBroken = false
    await user.click(within(list).getByRole('button', { name: 'Load more users' }))
    expect(await within(list).findByText('cleo@example.com')).toBeVisible()
    expect(within(list).queryByRole('alert')).not.toBeInTheDocument()
  })
})

describe('clean-up after deleted documents', () => {
  const NAME = 'Clean-up after deleted documents'

  it('counts each state, and lists what is open with IDs and reasons only', async () => {
    startSession(tokensFor('admin'))
    backend({
      cleanups: {
        counts: { pending: 1, confirming: 1, verified: 7, failed: 1 },
        items: [
          aCleanup('doc-failed', {
            status: 'failed',
            attempts: 10,
            last_error: 'vectors_unavailable',
          }),
          aCleanup('doc-waiting', { attempts: 2, last_error: 'a_new_code' }),
          aCleanup('doc-checking', { status: 'confirming' }),
        ],
      },
    })
    openApp('/admin')

    const part = await section(NAME)
    const table = await within(part).findByRole('table', { name: 'Open clean-ups' })
    expect(
      within(part)
        .getAllByRole('term')
        .map((label) => [label.textContent, label.nextElementSibling?.textContent]),
    ).toEqual([
      ['Waiting', '1'],
      ['Removed, not checked', '1'],
      ['Failed', '1'],
      ['Removed and checked', '7'],
    ])
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((heading) => heading.textContent),
    ).toEqual(['Document ID', 'Status', 'Tries', 'Last problem', 'Recorded', 'Next try'])
    expect(cellsOf(table).map((cells) => [...cells.slice(0, 4), cells[5]])).toEqual([
      ['doc-failed', 'Failed', '10', 'ChromaDB did not answer', 'Never'],
      ['doc-waiting', 'Waiting', '2', 'a_new_code', expect.stringMatching(/2026/)],
      ['doc-checking', 'Removed, not checked yet', '0', '–', expect.stringMatching(/2026/)],
    ])
    // A failed clean-up means that something of a deleted document may still be stored.
    expect(within(part).getByRole('alert')).toHaveTextContent('1 clean-up has failed.')
    expect(
      within(part).getByText('3 of 3 shown. Failed ones first, then those that wait longest.'),
    ).toBeVisible()
    expect(part).not.toHaveTextContent('owner-1/') // nothing that looks like a place of a file
    expect(within(part).queryByRole('button')).not.toBeInTheDocument() // read only
  })

  it('says so if nothing is waiting, and raises no alarm', async () => {
    startSession(tokensFor('admin'))
    backend({ cleanups: { ...NO_CLEANUPS, counts: { ...NO_CLEANUPS.counts, verified: 2 } } })
    openApp('/admin')

    const part = await section(NAME)
    expect(await within(part).findByText('Nothing is waiting to be removed.')).toBeVisible()
    expect(within(part).queryByRole('table')).not.toBeInTheDocument()
    expect(within(part).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('offers another try if they cannot be loaded, and keeps the rest of the page', async () => {
    startSession(tokensFor('admin'))
    let isBroken = true
    backend({
      first: ({ path }) =>
        isBroken && path === '/admin/cleanups' ? apiError(400, 'odd', 'Odd') : undefined,
    })
    const user = openApp('/admin')

    const part = await section(NAME)
    expect(await within(part).findByRole('alert')).toHaveTextContent('Odd')
    expect(await section('Users')).toBeVisible()

    isBroken = false
    await user.click(within(part).getByRole('button', { name: 'Try again' }))
    expect(await within(part).findByText('Nothing is waiting to be removed.')).toBeVisible()
  })
})

describe('the list of all documents', () => {
  const documents = [
    aDocument('3', { status: 'failed', owner_email: 'ben@example.com', type: 'video' }),
    aDocument('2', { status: 'queued', type: 'image', size_bytes: 30_000 }),
    aDocument('1'),
  ]

  it('shows owner, type, size and status, and loads more on request', async () => {
    startSession(tokensFor('admin'))
    const requests = backend({ documents })
    const user = openApp('/admin')

    const list = await section('Documents')
    const table = await within(list).findByRole('table', { name: 'All documents' })
    expect(
      within(table)
        .getAllByRole('columnheader')
        .map((heading) => heading.textContent),
    ).toEqual(['Owner', 'Type', 'Size', 'Status', 'Uploaded']) // no column for a file name
    expect(cellsOf(table).map((cells) => cells.slice(0, 4))).toEqual([
      ['ben@example.com', 'Video', '1.4 MB', expect.stringMatching(/Failed$/)],
      ['anna@example.com', 'Image', '29 KB', expect.stringMatching(/Waiting…$/)],
    ])

    await user.click(within(list).getByRole('button', { name: 'Load more documents' }))
    await within(list).findByText('3 of 3 shown, the newest first.')

    expect(cellsOf(table)).toHaveLength(3)
    expect(within(list).queryByRole('button')).not.toBeInTheDocument()
    expect(adminPaths(requests).filter((path) => path.startsWith('/admin/documents'))).toEqual([
      '/admin/documents?limit=10',
      '/admin/documents?limit=10&cursor=2',
    ])
  })

  it('says so if nobody has uploaded anything', async () => {
    startSession(tokensFor('admin'))
    backend()
    openApp('/admin')

    const list = await section('Documents')
    expect(await within(list).findByText('Nobody has uploaded a document yet.')).toBeVisible()
    expect(within(list).queryByRole('table')).not.toBeInTheDocument()
  })
})

describe('the formats of the admin page', () => {
  it('writes a sum with every digit that was recorded, and at least two', () => {
    expect(formatAmount('0')).toBe('$0.00')
    expect(formatAmount('0.10031200')).toBe('$0.100312')
    expect(formatAmount('0.00000031')).toBe('$0.00000031')
    expect(formatAmount('12.50000000')).toBe('$12.50')
  })

  it('writes storage in the unit that fits', () => {
    expect(formatStorage(0)).toBe('0 KB')
    expect(formatStorage(840_000)).toBe('820 KB')
    expect(formatStorage(1_500_000)).toBe('1.4 MB')
    expect(formatStorage(2.5 * 1024 ** 3)).toBe('2.5 GB')
    expect(formatStorage(40 * 1024 ** 3)).toBe('40 GB')
  })

  it('reads a day as a day in UTC, whatever the time zone of the browser is', () => {
    expect(formatDay('2026-12-19')).toMatch(/19/)
    expect(formatDay('2026-01-01')).toMatch(/1/)
    expect(formatDay('2026-01-01')).not.toMatch(/31/)
  })
})
