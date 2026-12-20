import { expect, test } from '@playwright/test'
import { fakeBackend, getOverflow, openLoggedIn } from './backend.ts'

const LONG_NAME = `${'a-very-long-file-name-without-any-space'.repeat(4)}.pdf`

function aDocument(filename: string, status: string, error_message: string | null = null) {
  return {
    id: filename,
    filename,
    type: 'pdf',
    size_bytes: 1_500_000,
    status,
    error_message,
    created_at: '2026-12-17T10:00:00Z',
    updated_at: '2026-12-17T10:00:00Z',
  }
}

test.beforeEach(({ page }) =>
  fakeBackend(page, [
    aDocument(LONG_NAME, 'processing'),
    aDocument('handbook.pdf', 'ready'),
    aDocument('scan.pdf', 'failed', 'The PDF contains no text. It may be a scan.'),
  ]),
)

test('looks like the approved design', async ({ page }) => {
  // These numbers come from the rendered HTML export of "7 · Simple white".
  await page.setViewportSize({ width: 1440, height: 900 })
  await openLoggedIn(page, '/documents')

  const header = page.getByRole('banner')
  expect((await header.boundingBox())?.height).toBe(76)
  await expect(header.getByText('DocuMind', { exact: true })).toHaveCSS('font-size', '26px')
  await expect(header.getByText('Anna Muster')).toHaveCSS('font-weight', '600')

  const main = page.getByRole('main')
  expect(await main.boundingBox()).toMatchObject({ x: 331, y: 76 })
  await expect(main).toHaveCSS('border-radius', '20px')
  await expect(main).toHaveCSS('border-color', 'rgb(230, 230, 232)')
  const title = page.getByRole('heading', { level: 1 })
  await expect(title).toHaveCSS('font-size', '22px')
  await expect(title).toHaveCSS('font-weight', '600')

  const sidebar = page.getByRole('navigation', { name: 'Main' })
  const link = sidebar.getByRole('link', { name: 'Documents' })
  expect(await link.boundingBox()).toEqual({ x: 22, y: 200, width: 287, height: 42 })
  await expect(link).toHaveCSS('background-color', 'rgb(242, 242, 243)')
  await expect(link).toHaveCSS('border-radius', '12px')
  const row = sidebar.getByRole('listitem').nth(1)
  expect((await row.boundingBox())?.height).toBe(56)
  await expect(row.getByText('handbook.pdf')).toHaveCSS('font-size', '15px')
  await expect(row.getByText('Ready')).toHaveCSS('color', 'rgb(21, 128, 61)')
})

for (const width of [320, 390, 767, 768, 1204, 1440]) {
  test(`fits into ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    await openLoggedIn(page, '/documents')
    await expect(page.getByRole('list', { name: 'Your documents' })).toBeVisible()
    expect(await getOverflow(page)).toBe(0)

    const menu = page.getByRole('button', { name: 'Open the menu' })
    await expect(menu).toBeVisible({ visible: width < 768 })
    if (width >= 768) return
    await menu.click()
    const dialog = page.getByRole('dialog', { name: 'Menu' })
    await expect(dialog.getByText('handbook.pdf')).toBeVisible()
    expect(await getOverflow(page)).toBe(0)
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
    await expect(menu).toBeFocused()
  })
}

test('opens the file picker and the user menu with the keyboard', async ({ page }) => {
  await openLoggedIn(page, '/documents')
  // Listening comes first, and one more step before the key. Listening tells Chrome to
  // report a file picker instead of opening one, but nobody waits until Chrome has heard
  // it. A key press reaches the page on a faster way, and can overtake that message on a
  // busy machine. Then the real picker opens, unseen, and no report ever comes. focus()
  // travels the same way as the message, so its answer means that the message is there.
  const picker = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: 'Upload Documents' }).focus()
  await page.keyboard.press('Enter')
  expect((await picker).isMultiple()).toBe(true)

  await page.getByRole('button', { name: 'Anna Muster' }).focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('menuitem', { name: 'Log out' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL('/login')
})
