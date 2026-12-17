import { expect, test, type Page } from '@playwright/test'

/** Plays the backend. Everything that a test does not expect is refused. */
async function fakeBackend(page: Page): Promise<void> {
  await page.route('**/api/v1/**', (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/v1', '')
    switch (path) {
      case '/auth/login':
      case '/auth/refresh':
        return route.fulfill({
          json: {
            access_token: 'access',
            refresh_token: 'refresh',
            token_type: 'bearer',
            expires_in: 900,
          },
        })
      case '/auth/me':
        return route.fulfill({
          json: { id: '1', email: 'anna@example.com', role: 'user', created_at: '2026-12-17' },
        })
      default:
        return route.fulfill({ status: 404, json: { code: 'not_found', message: path } })
    }
  })
}

test.beforeEach(({ page }) => fakeBackend(page))

test('looks like the approved design', async ({ page }) => {
  await page.goto('/login')
  await page.evaluate(() => document.fonts.ready)

  // These numbers come from the HTML export of "7 · Simple white".
  await expect(page.locator('body')).toHaveCSS('color', 'rgb(17, 17, 17)')
  await expect(page.locator('body')).toHaveCSS('font-family', /^"Inter Variable"/)
  expect(await page.evaluate(() => document.fonts.check('16px "Inter Variable"'))).toBe(true)

  const name = page.getByText('DocuMind', { exact: true })
  await expect(name).toHaveCSS('font-size', '26px')
  await expect(name).toHaveCSS('font-weight', '700')

  const button = page.getByRole('button', { name: 'Log in' })
  await expect(button).toHaveCSS('background-color', 'rgb(17, 17, 17)')
  await expect(button).toHaveCSS('height', '52px')
  await expect(button).toHaveCSS('border-radius', '14px')
  await expect(button).toHaveCSS('font-size', '17px')

  const card = page.locator('main > div').nth(1)
  await expect(card).toHaveCSS('border-color', 'rgb(230, 230, 232)')
  await expect(card).toHaveCSS('border-radius', '20px')
})

// 320 px is also what remains of 1280 px at 400% zoom.
for (const width of [320, 390, 768, 1440]) {
  test(`fits into ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    for (const path of ['/login', '/register']) {
      await page.goto(path)
      await page.getByRole('button', { name: /^(Log in|Create account)$/ }).click()
      await expect(page.getByLabel('Email')).toBeFocused()
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      )
      expect(overflow).toBe(0)
      await expect(page.getByRole('button', { name: 'Show password' })).toBeInViewport()
    }
  })
}

test('works with the keyboard alone', async ({ page }) => {
  await page.goto('/login')
  await page.keyboard.press('Tab')
  await expect(page.getByLabel('Email')).toBeFocused()
  await expect(page.getByLabel('Email')).toHaveCSS('outline-style', 'solid')
  await page.keyboard.type('anna@example.com')
  await page.keyboard.press('Tab')
  await page.keyboard.type('a long password')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Show password' })).toBeFocused()
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Log in' })).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'You are logged in' })).toBeVisible()
})

test('stays logged in after a reload, and not after the logout', async ({ page }) => {
  await page.goto('/login')
  await page.getByLabel('Email').fill('anna@example.com')
  await page.getByLabel('Password', { exact: true }).fill('a long password')
  await page.getByRole('button', { name: 'Log in' }).click()
  const heading = page.getByRole('heading', { name: 'You are logged in' })
  await expect(heading).toBeVisible()

  await page.reload()
  await expect(heading).toBeVisible()

  await page.getByRole('button', { name: 'Log out' }).click()
  await expect(page).toHaveURL('/login')
  expect(await page.evaluate(() => sessionStorage.length + localStorage.length)).toBe(0)
  await page.goBack()
  await expect(heading).not.toBeVisible()
})
