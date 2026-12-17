import type { Page } from '@playwright/test'

/** Plays the backend. Everything that a test does not expect is refused. */
export async function fakeBackend(
  page: Page,
  documents: unknown[] = [],
  chats: unknown[] = [],
): Promise<void> {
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
      case '/chat/sessions':
        return route.fulfill({ json: { items: chats, next_cursor: null } })
      case '/documents':
        return route.fulfill({ json: { items: documents } })
      default:
        return route.fulfill({ status: 404, json: { code: 'not_found', message: path } })
    }
  })
}

/** Opens the app as a user who has logged in before. */
export async function openLoggedIn(page: Page, path: string): Promise<void> {
  await page.goto('/login')
  await page.evaluate(() => sessionStorage.setItem('documind.refresh_token', 'refresh'))
  await page.goto(path)
  await page.getByRole('banner').waitFor()
  await page.evaluate(() => document.fonts.ready)
}

export async function logOut(page: Page): Promise<void> {
  await page.getByRole('button', { name: 'Anna Muster' }).click()
  await page.getByRole('menuitem', { name: 'Log out' }).click()
}

/** From 768 px, only the parts of the page scroll, and never the whole page. */
export function getVerticalOverflow(page: Page): Promise<number> {
  return page.evaluate(
    () => document.documentElement.scrollHeight - document.documentElement.clientHeight,
  )
}

export function getOverflow(page: Page): Promise<number> {
  return page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )
}
