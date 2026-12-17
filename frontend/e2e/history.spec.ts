import { expect, test, type Page } from '@playwright/test'
import { fakeBackend, getOverflow, getVerticalOverflow, openLoggedIn } from './backend.ts'

// The names of the design, so that positions can be compared.
const TITLES = ['Stolen laptop reporting time', 'Dental plan contribution', 'Referral bonus policy']
const LONG = `${'a-very-long-word-without-any-space'.repeat(5)} and many more words`

function aChat(id: number, title: string) {
  return {
    id: `c${id}`,
    title,
    created_at: '2026-01-05T10:00:00Z',
    updated_at: '2026-01-05T10:00:00Z',
  }
}

function aDocument(filename: string) {
  return {
    id: filename,
    filename,
    type: 'pdf',
    size_bytes: 1_500_000,
    status: 'ready',
    error_message: null,
    created_at: '2026-01-05T10:00:00Z',
    updated_at: '2026-01-05T10:00:00Z',
  }
}

/** Questions and answers from `first` to `last`, as the messages of one page. */
function messages(first: number, last: number) {
  return Array.from({ length: last - first + 1 }, (_, index) => first + index).flatMap((n) => {
    const source = { number: 1, document_id: 'd', chunk_id: 'c', filename: `${n}.pdf`, page: n }
    const common = { refused: false, created_at: '2026-01-05T10:00:00Z' }
    return [
      { ...common, id: `q${n}`, role: 'user', content: `Question ${n}?`, sources: [] },
      {
        ...common,
        id: `a${n}`,
        role: 'assistant',
        content: `Answer ${n}.\n\nIt has\n\nsome lines [1].`,
        sources: [source],
      },
    ]
  })
}

/** A chat with 15 questions, in two pages. */
async function serveChat(page: Page, title: string): Promise<void> {
  await page.route('**/api/v1/chat/sessions/c1?*', (route) => {
    const isSecond = new URL(route.request().url()).searchParams.get('cursor') === 'q6'
    return route.fulfill({
      json: isSecond
        ? { ...aChat(1, title), messages: messages(1, 5), next_cursor: null }
        : { ...aChat(1, title), messages: messages(6, 15), next_cursor: 'q6' },
    })
  })
}

test('looks like the approved design', async ({ page }) => {
  // These numbers come from the rendered HTML export of "7 · Simple white".
  await page.setViewportSize({ width: 1440, height: 900 })
  await fakeBackend(
    page,
    ['Employee Handbook.pdf', 'IT Policy.pdf', 'Product Manual.pdf'].map(aDocument),
    [...TITLES, 'Four', 'Five', 'Six'].map((title, index) => aChat(index + 1, title)),
  )
  await serveChat(page, 'Stolen laptop reporting time')
  await openLoggedIn(page, '/chats/c1')

  const sidebar = page.getByRole('navigation', { name: 'Main' })
  const heading = sidebar.getByRole('button', { name: 'Chat History' })
  expect(await heading.boundingBox()).toEqual({ x: 22, y: 564, width: 287, height: 30 })
  expect(await heading.locator('svg').first().boundingBox()).toMatchObject({ x: 36, width: 20 })
  for (const [index, title] of TITLES.entries()) {
    const row = sidebar.getByRole('link', { name: title })
    expect(await row.boundingBox()).toEqual({ x: 22, y: 598 + 41 * index, width: 287, height: 37 })
  }
  const active = sidebar.getByRole('link', { name: 'Stolen laptop reporting time' })
  await expect(active).toHaveCSS('background-color', 'rgb(242, 242, 243)')
  await expect(active).toHaveCSS('font-size', '15px')
  await expect(active).toHaveCSS('padding-left', '44px')
  await expect(sidebar.getByRole('link', { name: 'See all chats →' })).toHaveCSS(
    'font-weight',
    '600',
  )
  // "Chat" is marked as well, like in the design.
  await expect(sidebar.getByRole('link', { name: 'Chat', exact: true })).toHaveCSS(
    'background-color',
    'rgb(242, 242, 243)',
  )
})

for (const width of [320, 390, 767, 768, 1204, 1440]) {
  test(`long titles fit into ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await fakeBackend(page, [], [aChat(1, LONG), aChat(2, 'Short')])
    await serveChat(page, LONG)
    await openLoggedIn(page, '/chats/c1')
    const title = page.getByRole('heading', { level: 1 })
    await expect(title).toHaveText(LONG)
    await expect(page.getByRole('main').getByText('Question 15?')).toBeInViewport()
    expect(await getOverflow(page)).toBe(0)
    if (width >= 768) expect(await getVerticalOverflow(page)).toBe(0)
    // One line, and at most two on phones. 28 px is the height of a line there.
    expect((await title.boundingBox())?.height).toBe(width < 768 ? 2 * 28 : 40)

    if (width < 768) {
      await page.evaluate(() => window.scrollTo(0, 0))
      await page.getByRole('button', { name: 'Open the menu' }).click()
      await page.getByRole('dialog').getByRole('link', { name: 'Short' }).scrollIntoViewIfNeeded()
      expect(await getOverflow(page)).toBe(0)
      await page.keyboard.press('Escape')
    }
    await page.goto('/chats')
    await expect(page.getByRole('list', { name: 'Your chats' })).toBeVisible()
    expect(await getOverflow(page)).toBe(0)
  })
}

for (const width of [390, 1440]) {
  test(`earlier questions do not move the text away at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await fakeBackend(page)
    await serveChat(page, 'Chat')
    await openLoggedIn(page, '/chats/c1')
    await page.getByRole('button', { name: 'Show earlier questions' }).click()
    await expect(page.getByText('Question 1?', { exact: true })).toBeAttached()
    await expect(page.getByText('Question 6?', { exact: true })).toBeInViewport()
    await expect(page.getByText('Question 1?', { exact: true })).not.toBeInViewport()
  })
}

test('the sources say where they belong, also after a reload', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await fakeBackend(page)
  await serveChat(page, 'Chat')
  await openLoggedIn(page, '/chats/c1')
  await page.reload()
  const panel = page.getByRole('complementary', { name: 'Sources & Citations' })
  await expect(panel).toContainText('For: Question 15?')
  await page.getByRole('button', { name: 'Source 1: 14.pdf, page 14' }).first().click()
  await expect(panel).toContainText('For: Question 14?')
  await expect(panel.getByRole('listitem')).toHaveText('114.pdfPage 14')
  await panel.getByRole('button', { name: 'Close the sources' }).click()
  await expect(panel).toBeHidden()
})
