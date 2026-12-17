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
          json: {
            id: '1',
            email: 'anna@example.com',
            full_name: 'Anna Muster',
            role: 'user',
            created_at: '2026-12-17',
          },
        })
      default:
        return route.fulfill({ status: 404, json: { code: 'not_found', message: path } })
    }
  })
}

test.beforeEach(({ page }) => fakeBackend(page))

test('looks like the approved designs', async ({ page }) => {
  // These numbers come from the HTML exports of "8 · Log in" and "9 · Register".
  await page.setViewportSize({ width: 1440, height: 900 })
  for (const { path, title, button, formWidth } of [
    { path: '/login', title: 'Welcome back', button: 'Log in', formWidth: 400 },
    { path: '/register', title: 'Create your account', button: 'Create account', formWidth: 420 },
  ]) {
    await page.goto(path)
    await page.evaluate(() => document.fonts.ready)
    expect(await page.evaluate(() => document.fonts.check('16px "Inter Variable"'))).toBe(true)
    await expect(page.locator('body')).toHaveCSS('color', 'rgb(17, 17, 17)')
    await expect(page.getByText('DocuMind', { exact: true })).toHaveCSS('font-size', '22px')

    const panel = page.getByRole('complementary')
    expect(await panel.boundingBox()).toEqual({ x: 720, y: 16, width: 704, height: 868 })
    await expect(panel).toHaveCSS('background-color', 'rgb(246, 246, 247)')
    await expect(panel).toHaveCSS('border-radius', '24px')
    await expect(panel.getByRole('heading', { level: 2 })).toHaveCSS('font-size', '36px')

    expect((await page.locator('form').boundingBox())?.width).toBe(formWidth)
    await expect(page.getByRole('heading', { name: title })).toHaveCSS('font-size', '32px')
    await expect(page.getByLabel(/email/i)).toHaveCSS('height', '48px')
    await expect(page.getByLabel(/email/i)).toHaveCSS('border-radius', '12px')
    const submit = page.getByRole('button', { name: button })
    await expect(submit).toHaveCSS('background-color', 'rgb(17, 17, 17)')
    await expect(submit).toHaveCSS('height', '50px')
    await expect(submit).toHaveCSS('border-radius', '12px')
  }
})

test('shows the panel only if both halves have enough room', async ({ page }) => {
  await page.goto('/register')
  await page.setViewportSize({ width: 1072, height: 900 })
  await expect(page.getByRole('complementary')).toBeVisible()
  await page.setViewportSize({ width: 1071, height: 900 })
  await expect(page.getByRole('complementary')).toBeHidden()
})

function getOverflow(page: Page): Promise<number> {
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
}

// 320 px is also what remains of 1280 px at 400% zoom.
for (const width of [320, 390, 768, 1072, 1440]) {
  test(`fits into ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 })
    for (const [path, firstField] of [
      ['/login', 'Email'],
      ['/register', 'Full name'],
    ] as const) {
      await page.goto(path)
      await page.getByRole('button', { name: /^(Log in|Create account)$/ }).click()
      await expect(page.getByLabel(firstField)).toBeFocused()
      expect(await getOverflow(page)).toBe(0)
    }

    await page.evaluate(() => sessionStorage.setItem('documind.refresh_token', 'refresh'))
    await page.goto('/')
    await expect(page.getByText('AM', { exact: true })).toBeVisible() // the initials
    expect(await getOverflow(page)).toBe(0)
    await expect(page.getByRole('button', { name: 'Log out' })).toBeInViewport({ ratio: 1 })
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
