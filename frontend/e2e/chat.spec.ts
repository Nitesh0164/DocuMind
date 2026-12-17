import { expect, test, type Page } from '@playwright/test'
import { fakeBackend, getOverflow, openLoggedIn } from './backend.ts'

// The conversation of the design, so that positions and line breaks can be compared.
const QUESTION =
  'My work laptop was stolen. How quickly do I need to report it to the company and to the police?'
const ANSWER = `You need to report a stolen company laptop in two steps:

1. **Report to the company:** Within **24 hours** of the theft. This helps the IT team secure your account, remotely wipe the device and protect company data [1]
2. **Report to the police:** File a police report within **48 hours** of the theft and share the report number with the IT team [2]

These timelines are stated in the Employee Handbook under the “Lost or Stolen Company Equipment” section.`

function aSource(number: number, filename: string) {
  const place = { type: 'pdf', page: 18, start_seconds: null, end_seconds: null }
  return { number, document_id: 'd', chunk_id: `c${number}`, filename, ...place }
}

async function answerWith(page: Page, text: string, changes: object = {}): Promise<void> {
  const done = {
    session_id: 's',
    message_id: 'm',
    refused: false,
    sources: [aSource(1, 'Employee Handbook.pdf'), aSource(2, 'Employee Handbook.pdf')],
    cost_usd: '0.00031200',
    cost_is_estimate: false,
    ...changes,
  }
  const body = `event: text\ndata: ${JSON.stringify({ text })}\n\nevent: done\ndata: ${JSON.stringify(done)}\n\n`
  await page.route('**/api/v1/chat', (route) =>
    route.fulfill({ contentType: 'text/event-stream', body }),
  )
}

const input = (page: Page) => page.getByRole('textbox', { name: 'Ask a question' })

async function ask(page: Page, question = QUESTION): Promise<void> {
  await input(page).fill(question)
  await page.keyboard.press('Enter')
  await expect(page.getByText('The answer is complete.')).toBeAttached()
}

test.beforeEach(({ page }) => fakeBackend(page))

test('looks like the approved design', async ({ page }) => {
  // These numbers come from the rendered HTML export of "7 · Simple white".
  await page.setViewportSize({ width: 1440, height: 900 })
  await answerWith(page, ANSWER)
  await openLoggedIn(page, '/')
  await ask(page)
  await page.mouse.move(0, 0)

  const sidebar = page.getByRole('navigation', { name: 'Main' })
  const newChat = sidebar.getByRole('button', { name: 'New Chat' })
  expect(await newChat.boundingBox()).toEqual({ x: 22, y: 84, width: 287, height: 52 })
  await expect(newChat).toHaveCSS('background-color', 'rgb(17, 17, 17)')
  const chatLink = sidebar.getByRole('link', { name: 'Chat' })
  expect(await chatLink.boundingBox()).toEqual({ x: 22, y: 154, width: 287, height: 42 })

  const panel = page.getByRole('complementary', { name: 'Sources & Citations' })
  expect(await panel.boundingBox()).toMatchObject({ x: 1062, y: 76, width: 362 })

  const count = await panel.getByText('Sources (2)').boundingBox()
  expect(count).toMatchObject({ x: 1083, y: 147, height: 44 })
  const icon = await page.getByRole('main').locator('svg').first().boundingBox()
  expect(icon?.width).toBe(26) // also beside a title that is too long

  const question = page.getByRole('main').getByText(QUESTION).last()
  expect(await question.boundingBox()).toMatchObject({ x: 414, y: 176, height: 76 })
  await expect(question).toHaveCSS('background-color', 'rgb(242, 242, 243)')
  await expect(question).toHaveCSS('border-radius', '16px')
  const firstLine = await page.getByText(/^You need to report/).boundingBox()
  expect(firstLine?.x).toBe(435)
  expect(Math.abs((firstLine?.y ?? 0) - 305)).toBeLessThanOrEqual(1)

  const citation = page.getByRole('main').getByText('[1]')
  await expect(citation).toHaveCSS('font-size', '13px')
  await expect(citation).toHaveCSS('font-weight', '600')
  expect(Math.round((await citation.boundingBox())?.height ?? 0)).toBe(18)
  const chip = page
    .getByRole('list', { name: 'Sources of this answer' })
    .getByRole('button')
    .first()
  expect((await chip.boundingBox())?.height).toBe(44)
  const send = page.getByRole('button', { name: 'Send' })
  expect(await send.boundingBox()).toMatchObject({ width: 56, height: 44 })
  await expect(send).toHaveCSS('opacity', '1')
})

for (const width of [320, 390, 768, 1203, 1204, 1440]) {
  test(`fits into ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    const long = 'a-very-long-word-without-any-space'.repeat(6)
    await answerWith(page, `${long} [1]\n\n1. ${long}`, {
      sources: [aSource(1, `${long}.pdf`)],
    })
    await openLoggedIn(page, '/')
    await ask(page, `Why ${long}?`)
    expect(await getOverflow(page)).toBe(0)
    await expect(input(page)).toBeInViewport({ ratio: 1 })
    const chips = page.getByRole('list', { name: 'Sources of this answer' })
    const form = page.locator('form')
    const bottomOf = async () => {
      const [last, next] = [await chips.boundingBox(), await form.boundingBox()]
      return (next?.y ?? 0) - ((last?.y ?? 0) + (last?.height ?? 0))
    }
    await expect.poll(bottomOf).toBeGreaterThanOrEqual(0) // the input does not cover it
    expect((await input(page).boundingBox())?.height).toBe(40) // one line

    const isWide = width >= 1204
    const column = page.getByRole('complementary', { name: 'Sources & Citations' })
    await expect(column).toBeVisible({ visible: isWide })

    const citation = page.getByRole('button', { name: /^Source 1/ }).first()
    await citation.click()
    const panel = isWide ? column : page.getByRole('dialog', { name: 'Sources & Citations' })
    await expect(panel.locator('[aria-current=true]')).toBeInViewport()
    expect(await getOverflow(page)).toBe(0)
    if (isWide) return
    await page.keyboard.press('Escape')
    await expect(panel).toBeHidden()
    await expect(citation).toBeFocused()
  })
}

for (const width of [320, 1440]) {
  test(`shows the preview of an image at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await answerWith(page, 'The shop opens at nine [1].', {
      sources: [{ ...aSource(1, 'sign.png'), type: 'image', page: null }],
    })
    // Four times as high as it is wide.
    const picture = '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="1200"/>'
    let login = ''
    await page.route('**/api/v1/documents/d/thumbnail', (route) => {
      login = route.request().headers()['authorization'] ?? ''
      return route.fulfill({ contentType: 'image/svg+xml', body: picture })
    })
    await openLoggedIn(page, '/')
    await ask(page)
    await page.getByRole('button', { name: 'Source 1: sign.png' }).first().click()

    const preview = page.getByRole('img', { name: 'Preview of sign.png' })
    await expect(preview).toBeInViewport({ ratio: 1 })
    expect((await preview.boundingBox())?.height).toBe(160)
    expect(await preview.evaluate((image: HTMLImageElement) => image.naturalHeight)).toBe(1200)
    expect(login).toBe('Bearer access')
    expect(await getOverflow(page)).toBe(0)
  })
}

for (const width of [320, 1440]) {
  test(`plays a video from the cited second at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await answerWith(page, 'The door opens [1].', {
      sources: [
        {
          ...aSource(1, 'film.mp4'),
          type: 'video',
          page: null,
          start_seconds: 30,
          end_seconds: 60,
        },
      ],
    })
    let login = ''
    await page.route('**/api/v1/documents/d/video', (route) => {
      login = route.request().headers()['authorization'] ?? ''
      return route.fulfill({ contentType: 'video/mp4', path: 'e2e/film.mp4' })
    })
    await openLoggedIn(page, '/')
    await ask(page)
    await page.getByRole('button', { name: 'Source 1: film.mp4, 0:30–1:00' }).first().click()
    await page.getByRole('button', { name: 'Play from 0:30' }).click()

    const video = page.getByLabel('Video film.mp4')
    await expect(video).toBeVisible()
    const getSecond = () => video.evaluate((element: HTMLVideoElement) => element.currentTime)
    await expect.poll(getSecond).toBeGreaterThan(30.2) // it is really playing
    expect(await getSecond()).toBeLessThan(40)
    expect(login).toBe('Bearer access')
    expect(await getOverflow(page)).toBe(0)
  })
}

test('loads and runs nothing that an answer contains', async ({ page }) => {
  const outside: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).hostname !== 'localhost') outside.push(request.url())
  })
  page.on('dialog', () => outside.push('a dialog'))
  await answerWith(
    page,
    '<img src="https://evil.example/a" onerror="alert(1)"><script>alert(1)</script> ' +
      '![x](https://evil.example/b) [x](javascript:alert(1)) <iframe src="https://evil.example">',
    { sources: [] },
  )
  await openLoggedIn(page, '/')
  await ask(page)
  await expect(page.getByText('<img src="https://evil.example/a"')).toBeVisible()
  await expect(page.getByRole('main').locator('img, script, iframe, a')).toHaveCount(0)
  expect(outside).toEqual([])
})

test('stays where the user reads, and goes down with a new question', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 600 })
  await answerWith(page, Array(60).fill('A line.').join('\n\n'))
  await openLoggedIn(page, '/')
  await ask(page)
  const region = page.getByRole('region', { name: 'Conversation' })
  const distance = () => region.evaluate((e) => e.scrollHeight - e.clientHeight - e.scrollTop)
  await expect.poll(distance).toBeLessThan(3)

  await region.evaluate((e) => e.scrollTo(0, 100))
  await input(page).fill('A draft')
  expect(await region.evaluate((e) => e.scrollTop)).toBe(100)
  await page.keyboard.press('Enter')
  await expect.poll(distance).toBeLessThan(3)
})
