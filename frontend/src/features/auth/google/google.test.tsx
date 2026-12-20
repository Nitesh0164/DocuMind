import { act, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { startSession } from '@/api/session'
import { openApp, tokensFor, workingBackend } from '@/test/app'
import { apiError, deferred, fakeApi, json, type FakeRequest } from '@/test/fakeApi'
import type { GoogleButtonOptions, GoogleIdConfiguration } from './gis.ts'

const CLIENT_ID = '1234-tests.apps.googleusercontent.com'
const SCRIPT = 'script[src="https://accounts.google.com/gsi/client"]'
const CONFLICT = 'An account with this email already exists. Log in with your email and password.'
const NINE_MINUTES = 9 * 60_000

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  document.head.querySelectorAll(SCRIPT).forEach((script) => script.remove())
})

let tokens = 0

/** A token as Google makes it: three parts, and the nonce is in the middle one. */
function tokenFor(nonce: string): string {
  tokens += 1 // no two tokens of Google are the same
  const claims = btoa(JSON.stringify({ nonce, iat: tokens }))
  return `header.${claims.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')}.signature`
}

/** The script of Google, as far as our page uses it. */
function fakeGoogle() {
  const google = {
    initialized: [] as GoogleIdConfiguration[],
    drawn: [] as { parent: HTMLElement; options: GoogleButtonOptions }[],
    prompts: 0,
    /** What Google does after the user has chosen an account in its window. */
    answer(credential?: string) {
      const settings = google.initialized.at(-1)
      if (!settings) throw new Error('Google was not set up')
      settings.callback({ credential: credential ?? tokenFor(settings.nonce) })
    },
  }
  vi.stubGlobal('google', {
    accounts: {
      id: {
        initialize: (settings: GoogleIdConfiguration) => google.initialized.push(settings),
        renderButton: (parent: HTMLElement, options: GoogleButtonOptions) => {
          google.drawn.push({ parent, options })
          const button = document.createElement('button')
          button.type = 'button'
          button.textContent = 'Continue with Google'
          button.addEventListener('click', () => google.answer())
          parent.replaceChildren(button)
        },
        // Must never be called: it would show One Tap.
        prompt: () => {
          google.prompts += 1
        },
      },
    },
  })
  return google
}

type Special = (request: FakeRequest, count: number) => Response | Promise<Response> | undefined

/** A server with Google login switched on. `special` can answer a request differently. */
function googleBackend(special: Special = () => undefined): FakeRequest[] {
  const counts = new Map<string, number>()
  return fakeApi(
    (request) => {
      const count = (counts.get(request.path) ?? 0) + 1
      counts.set(request.path, count)
      const answer = special(request, count)
      if (answer) return answer
      if (request.path === '/auth/providers') return json(200, { google: { client_id: CLIENT_ID } })
      if (request.path === '/auth/google/nonce') {
        return json(200, { nonce: `nonce-${count}`, secret: `secret-${count}`, expires_in: 600 })
      }
      if (request.path === '/auth/google') return json(200, tokensFor('anna'))
      return workingBackend(request)
    },
    { providers: true },
  )
}

const sentTo = (requests: FakeRequest[], path: string) =>
  requests.filter((request) => request.path === path)
const googleButton = () => screen.findByRole('button', { name: 'Continue with Google' })
const loggedIn = () => screen.findByRole('heading', { level: 1, name: 'New Chat' })
const loginPage = () => screen.findByRole('heading', { level: 1, name: 'Welcome back' })

describe('without Google login on the server', () => {
  it('shows only the form, and asks for nothing of Google', async () => {
    const requests = fakeApi(
      (request) =>
        request.path === '/auth/providers' ? json(200, { google: null }) : workingBackend(request),
      { providers: true },
    )
    const google = fakeGoogle()
    openApp('/login')

    expect(await loginPage()).toBeVisible()
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))

    expect(screen.queryByText('or')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Google/ })).not.toBeInTheDocument()
    expect(google.initialized).toHaveLength(0)
    expect(document.head.querySelector(SCRIPT)).toBeNull()
    // One question, and nothing after its answer.
    expect(requests.map((request) => request.path)).toEqual(['/auth/providers'])
    expect(screen.getByRole('button', { name: 'Log in' })).toBeVisible()
  })

  it.each([
    ['an error of the server', () => apiError(500, 'internal_error')],
    ['an answer that is not ours', () => new Response('<html>', { status: 502 })],
    ['no answer at all', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('shows only the form after %s, and asks once', async (_, answer) => {
    const requests = googleBackend((request) =>
      request.path === '/auth/providers' ? answer() : undefined,
    )
    const user = openApp('/login')
    await user.type(await screen.findByLabelText('Email'), 'anna@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery{Enter}')

    // The password login does not depend on the question about Google.
    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/providers')).toHaveLength(1)
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(0)
  })
})

describe('the button', () => {
  it('is on the login page, below the form, and is the official one', async () => {
    const requests = googleBackend()
    const google = fakeGoogle()
    openApp('/login')

    const button = await googleButton()

    expect(screen.getByText('or')).toBeVisible()
    // Below "Log in", above the link to the registration.
    const order = (a: Element, b: Element) => a.compareDocumentPosition(b)
    const submit = screen.getByRole('button', { name: 'Log in' })
    const link = screen.getByRole('link', { name: 'Create an account' })
    expect(order(submit, button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(order(button, link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(google.drawn.at(-1)?.options).toEqual({
      type: 'standard',
      theme: 'outline',
      size: 'large',
      text: 'continue_with',
      shape: 'rectangular',
      logo_alignment: 'left',
      width: '400',
      locale: 'en',
    })
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
  })

  it('is on the registration page as well, and the form is still there', async () => {
    googleBackend()
    fakeGoogle()
    openApp('/register')

    expect(await googleButton()).toBeVisible()
    expect(screen.getByRole('button', { name: 'Create account' })).toBeVisible()
    expect(screen.getByLabelText('Confirm password')).toBeVisible()
  })

  it('sets Google up once, with a click needed and without One Tap', async () => {
    const requests = googleBackend()
    const google = fakeGoogle()
    // React StrictMode shows every component, removes it and shows it again.
    openApp('/login', { strict: true })
    await googleButton()
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))

    expect(sentTo(requests, '/auth/providers')).toHaveLength(1)
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
    expect(google.initialized).toHaveLength(1)
    expect(google.initialized[0]).toMatchObject({
      client_id: CLIENT_ID,
      nonce: 'nonce-1',
      auto_select: false, // nobody is logged in without a click
      ux_mode: 'popup',
    })
    expect(google.prompts).toBe(0)
    expect(screen.getAllByRole('button', { name: 'Continue with Google' })).toHaveLength(1)
  })

  it('shows a place for the button while it is on its way, and no second one', async () => {
    const start = deferred<Response>()
    googleBackend((request) => (request.path === '/auth/google/nonce' ? start.promise : undefined))
    fakeGoogle()
    openApp('/login')

    expect(await screen.findByRole('status', { name: 'Loading Google sign-in' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Continue with Google' })).not.toBeInTheDocument()

    start.resolve(json(200, { nonce: 'nonce-1', secret: 'secret-1', expires_in: 600 }))

    expect(await googleButton()).toBeVisible()
    expect(screen.queryByRole('status', { name: 'Loading Google sign-in' })).not.toBeInTheDocument()
  })

  it('keeps the secret in memory only', async () => {
    googleBackend()
    const google = fakeGoogle()
    openApp('/login')
    await googleButton()

    const places = [
      JSON.stringify(Object.entries(sessionStorage)),
      JSON.stringify(Object.entries(localStorage)),
      document.cookie,
      window.location.href,
      document.documentElement.outerHTML,
      JSON.stringify(google.initialized), // Google gets the nonce, and never the secret
    ]

    for (const place of places) {
      expect(place).not.toContain('secret-1')
    }
    expect(JSON.stringify(google.initialized)).toContain('nonce-1')
  })
})

describe('a login with Google', () => {
  it('sends the token with the secret, and opens the app with our own session', async () => {
    const requests = googleBackend()
    fakeGoogle()
    const user = openApp('/login')

    await user.click(await googleButton())

    expect(await loggedIn()).toBeVisible()
    const [sent] = sentTo(requests, '/auth/google')
    expect(sent?.method).toBe('POST')
    expect(sent?.body).toEqual({ credential: expect.any(String), secret: 'secret-1' })
    expect((sent?.body as { credential: string }).credential.split('.')).toHaveLength(3)
    // The same session as after a password login: the refresh token in the tab, the
    // access token on the requests.
    expect(sessionStorage.getItem('documind.refresh_token')).toBe('anna-refresh')
    expect(sentTo(requests, '/auth/me')[0]?.token).toBe('anna')
    expect(screen.getByRole('banner')).toHaveTextContent('anna Muster')
  })

  it('works from the registration page, and goes back to the page that was asked for', async () => {
    googleBackend()
    fakeGoogle()
    const user = openApp('/documents')
    await user.click(await screen.findByRole('link', { name: 'Create an account' }))

    await user.click(await googleButton())

    expect(await screen.findByRole('heading', { level: 1, name: 'Documents' })).toBeVisible()
  })

  it('says that it is working, and hides the button meanwhile', async () => {
    const answer = deferred<Response>()
    const requests = googleBackend((request) =>
      request.path === '/auth/google' ? answer.promise : undefined,
    )
    const google = fakeGoogle()
    const user = openApp('/login')

    await user.click(await googleButton())

    expect(await screen.findByText('Signing in with Google…')).toBeVisible()
    expect(screen.getByRole('button', { name: 'Continue with Google' }).parentElement).toHaveClass(
      'invisible',
    )
    // A second answer of Google while the first is being checked is dropped.
    act(() => google.answer())
    act(() => google.answer())
    answer.resolve(json(200, tokensFor('anna')))

    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google')).toHaveLength(1)
  })

  it('sends an answer that Google gives twice only once', async () => {
    const requests = googleBackend((request) =>
      request.path === '/auth/google'
        ? apiError(429, 'rate_limited', 'Too many requests.')
        : undefined,
    )
    const google = fakeGoogle()
    openApp('/login')
    await googleButton()
    const token = tokenFor('nonce-1')

    act(() => google.answer(token))
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many requests.')
    act(() => google.answer(token)) // the same token again, after the first is finished

    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    expect(sentTo(requests, '/auth/google')).toHaveLength(1)
  })

  it.each([[{}], [{ credential: '' }], [{ credential: 5 }], [{ credential: null }]])(
    'ignores an answer without a token: %j',
    async (response) => {
      const requests = googleBackend()
      const google = fakeGoogle()
      openApp('/login')
      await googleButton()

      act(() => google.initialized[0]?.callback(response))

      expect(sentTo(requests, '/auth/google')).toHaveLength(0)
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      expect(await googleButton()).toBeVisible()
    },
  )

  it.each([
    ['of a login that this page did not start', () => tokenFor('nonce-of-somebody-else')],
    ['that cannot be read', () => 'not-a-token'],
    ['without a nonce', () => `header.${btoa('{}')}.signature`],
  ])('refuses a token %s without sending a secret', async (_, token) => {
    const requests = googleBackend()
    const google = fakeGoogle()
    openApp('/login')
    await googleButton()

    act(() => google.answer(token()))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This sign-in with Google has expired. Please try again.',
    )
    expect(sentTo(requests, '/auth/google')).toHaveLength(0)
    expect(await googleButton()).toBeVisible() // the next click still works
  })

  it('ignores an answer of Google that arrives after a login with the password', async () => {
    const requests = googleBackend()
    const google = fakeGoogle()
    openApp('/login')
    await googleButton()

    act(() => startSession(tokensFor('ben')))
    expect(await loggedIn()).toBeVisible()
    act(() => google.answer()) // Google's window was still open

    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    expect(sentTo(requests, '/auth/google')).toHaveLength(0)
    expect(sessionStorage.getItem('documind.refresh_token')).toBe('ben-refresh')
  })
})

describe('a login that the server refuses', () => {
  it('explains an account conflict, keeps the form, and is ready for another account', async () => {
    const requests = googleBackend((request, count) =>
      request.path === '/auth/google' && count === 1
        ? apiError(409, 'account_exists', CONFLICT)
        : undefined,
    )
    const google = fakeGoogle()
    const user = openApp('/login')
    await user.type(await screen.findByLabelText('Email'), 'anna@example.com')

    await user.click(await googleButton())

    expect(await screen.findByRole('alert')).toHaveTextContent(CONFLICT)
    expect(screen.getByLabelText('Email')).toHaveValue('anna@example.com')
    expect(screen.getByRole('button', { name: 'Log in' })).toBeVisible()
    // The server has used the nonce up. One new one, and one new setup of Google.
    await waitFor(() => expect(google.initialized).toHaveLength(2))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
    expect(google.initialized[1]?.nonce).toBe('nonce-2')

    await user.click(await googleButton())

    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google')[1]?.body).toMatchObject({ secret: 'secret-2' })
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
  })

  it.each([
    [401, 'google_nonce_invalid', 'This sign-in with Google has expired. Please try again.'],
    [401, 'google_token_invalid', 'The sign-in with Google did not work. Try again.'],
    [
      403,
      'google_email_not_verified',
      'Google has not verified the email address of this account.',
    ],
  ])('shows a refusal (%i %s) and gets a new nonce for the next try', async (...refusal) => {
    const requests = googleBackend((request, count) =>
      request.path === '/auth/google' && count === 1 ? apiError(...refusal) : undefined,
    )
    const google = fakeGoogle()
    const user = openApp('/login')

    await user.click(await googleButton())

    expect(await screen.findByRole('alert')).toHaveTextContent(refusal[2])
    await waitFor(() => expect(google.initialized).toHaveLength(2))

    await user.click(await googleButton())

    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
  })

  it.each([
    [429, 'rate_limited', 'Too many requests. Please try again in 42 seconds.'],
    [503, 'rate_limit_unavailable', 'DocuMind is not available right now. Please try again.'],
    [503, 'google_unavailable', 'Google login is not available right now. Try again.'],
  ])('shows a refusal for now (%i %s) and keeps the nonce', async (...refusal) => {
    const requests = googleBackend((request, count) =>
      request.path === '/auth/google' && count === 1 ? apiError(...refusal) : undefined,
    )
    const google = fakeGoogle()
    const user = openApp('/login')

    await user.click(await googleButton())

    expect(await screen.findByRole('alert')).toHaveTextContent(refusal[2])
    // The server did not look at this login, so its nonce is still good. Nothing is asked
    // again by itself.
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
    expect(sentTo(requests, '/auth/google')).toHaveLength(1)
    expect(google.initialized).toHaveLength(1)

    await user.click(await googleButton())

    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google')[1]?.body).toMatchObject({ secret: 'secret-1' })
  })

  it('shows a lost connection and keeps the nonce', async () => {
    const requests = googleBackend((request, count) =>
      request.path === '/auth/google' && count === 1
        ? Promise.reject(new TypeError('Failed to fetch'))
        : undefined,
    )
    fakeGoogle()
    const user = openApp('/login')

    await user.click(await googleButton())

    expect(await screen.findByRole('alert')).toHaveTextContent('DocuMind cannot be reached')
    await user.click(await googleButton())
    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
  })

  it('never sends the secret of a refused login again', async () => {
    const requests = googleBackend((request) =>
      request.path === '/auth/google' ? apiError(409, 'account_exists', CONFLICT) : undefined,
    )
    const google = fakeGoogle()
    const user = openApp('/login')
    await user.click(await googleButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(CONFLICT)
    await waitFor(() => expect(google.initialized).toHaveLength(2))

    // A late, second answer of Google for the login that the server has refused already.
    act(() => google.answer(tokenFor('nonce-1')))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This sign-in with Google has expired. Please try again.',
    )
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    expect(sentTo(requests, '/auth/google')).toHaveLength(1)
  })

  it('says so if the server has switched Google login off meanwhile', async () => {
    googleBackend((request) =>
      request.path === '/auth/google' ? apiError(404, 'not_found', 'Not Found') : undefined,
    )
    fakeGoogle()
    const user = openApp('/login')

    await user.click(await googleButton())

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Google sign-in is not available right now.',
    )
  })

  it('does not take its message to the other page', async () => {
    googleBackend((request) =>
      request.path === '/auth/google' ? apiError(409, 'account_exists', CONFLICT) : undefined,
    )
    fakeGoogle()
    const user = openApp('/login')
    await user.click(await googleButton())
    expect(await screen.findByRole('alert')).toHaveTextContent(CONFLICT)

    await user.click(screen.getByRole('link', { name: 'Create an account' }))

    expect(await screen.findByRole('heading', { name: 'Create your account' })).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(await googleButton()).toBeVisible()
  })
})

describe('when the button cannot be shown', () => {
  it.each([
    [429, 'rate_limited', 'Too many requests. Please try again in 42 seconds.'],
    [503, 'google_unavailable', 'Google login is not available right now. Try again.'],
    [503, 'rate_limit_unavailable', 'DocuMind is not available right now. Please try again.'],
  ])('explains a refused start (%i %s) and tries again only on a click', async (...refusal) => {
    const requests = googleBackend((request, count) =>
      request.path === '/auth/google/nonce' && count === 1 ? apiError(...refusal) : undefined,
    )
    const google = fakeGoogle()
    const user = openApp('/login', { strict: true })

    expect(await screen.findByRole('alert')).toHaveTextContent(refusal[2])
    expect(screen.queryByRole('button', { name: 'Continue with Google' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log in' })).toBeVisible() // the form still works
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))
    // Coming back to the tab is not a reason to ask again either. Only the click is.
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
      await new Promise((resolve) => setTimeout(resolve, 20))
    })
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1) // no try by itself
    expect(google.initialized).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Try Google sign-in again' }))

    expect(await googleButton()).toBeVisible()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
  })

  it('explains a script of Google that does not load, and asks the server for nothing', async () => {
    const requests = googleBackend()
    const user = openApp('/login')
    await waitFor(() => expect(document.head.querySelector(SCRIPT)).not.toBeNull())
    const script = document.head.querySelector<HTMLScriptElement>(SCRIPT)
    expect(script?.async).toBe(true)

    act(() => {
      script?.dispatchEvent(new Event('error')) // blocked, or no connection
    })

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Google sign-in could not be loaded. Check your connection, or log in with your email and password.',
    )
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(0)
    expect(document.head.querySelector(SCRIPT)).toBeNull()

    // The next try adds the script again. This time it arrives.
    await user.click(screen.getByRole('button', { name: 'Try Google sign-in again' }))
    const google = fakeGoogle()
    act(() => {
      document.head.querySelector(SCRIPT)?.dispatchEvent(new Event('load'))
    })

    expect(await googleButton()).toBeVisible()
    expect(document.head.querySelectorAll(SCRIPT)).toHaveLength(1)
    expect(google.initialized).toHaveLength(1)
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
  })

  it('adds the script once, even if the page is shown twice', async () => {
    googleBackend()
    openApp('/login', { strict: true })

    await waitFor(() => expect(document.head.querySelector(SCRIPT)).not.toBeNull())
    await act(() => new Promise((resolve) => setTimeout(resolve, 20)))

    expect(document.head.querySelectorAll(SCRIPT)).toHaveLength(1)
  })

  it('gives up on a script that neither loads nor fails', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    googleBackend()
    openApp('/login')
    await waitFor(() => expect(document.head.querySelector(SCRIPT)).not.toBeNull())

    await act(() => vi.advanceTimersByTimeAsync(10_000))

    expect(await screen.findByRole('alert')).toHaveTextContent('Google sign-in could not be loaded')
  })
})

describe('moving between pages', () => {
  it('uses one nonce and one setup for the login and the registration page', async () => {
    const requests = googleBackend()
    const google = fakeGoogle()
    const user = openApp('/login', { strict: true })
    await googleButton()

    await user.click(screen.getByRole('link', { name: 'Create an account' }))
    await googleButton()
    await user.click(screen.getByRole('link', { name: 'Log in' }))
    const button = await googleButton()

    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
    expect(sentTo(requests, '/auth/providers')).toHaveLength(1)
    expect(google.initialized).toHaveLength(1)
    // Each page has its own place for the button, so the button itself is drawn again.
    expect(google.drawn.at(-1)?.parent).toContainElement(button)
    expect(screen.getAllByRole('button', { name: 'Continue with Google' })).toHaveLength(1)

    await user.click(button)
    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google')[0]?.body).toMatchObject({ secret: 'secret-1' })
  })

  it('starts from nothing after a logout', async () => {
    const requests = googleBackend()
    const google = fakeGoogle()
    const user = openApp('/login')
    await user.click(await googleButton())
    expect(await loggedIn()).toBeVisible()

    await user.click(screen.getByRole('button', { name: /anna Muster/ }))
    await user.click(await screen.findByRole('menuitem', { name: 'Log out' }))

    expect(await loginPage()).toBeVisible()
    await googleButton()
    // The first nonce is used up, so the second login gets its own.
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
    expect(google.initialized.map((settings) => settings.nonce)).toEqual(['nonce-1', 'nonce-2'])
  })
})

describe('a page that stays open', () => {
  it('gets a new nonce before the old one ends, and draws the button again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const requests = googleBackend()
    const google = fakeGoogle()
    openApp('/login')
    const first = await googleButton()

    await act(() => vi.advanceTimersByTimeAsync(NINE_MINUTES - 5000))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1) // not earlier than needed
    await act(() => vi.advanceTimersByTimeAsync(5000))

    await waitFor(() => expect(google.initialized).toHaveLength(2))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
    expect(google.initialized[1]?.nonce).toBe('nonce-2')
    const second = await googleButton()
    expect(second).not.toBe(first)
    expect(screen.getAllByRole('button', { name: 'Continue with Google' })).toHaveLength(1)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('still finishes a login that was started with the nonce before', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const requests = googleBackend()
    const google = fakeGoogle()
    openApp('/login')
    await googleButton()
    await act(() => vi.advanceTimersByTimeAsync(NINE_MINUTES))
    await waitFor(() => expect(google.initialized).toHaveLength(2))

    // Google's window was opened before the new nonce came, and answers only now.
    act(() => google.answer(tokenFor('nonce-1')))

    expect(await loggedIn()).toBeVisible()
    expect(sentTo(requests, '/auth/google')[0]?.body).toMatchObject({ secret: 'secret-1' })
  })

  it('does not ask for a nonce while the tab is in the background', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const requests = googleBackend()
    const google = fakeGoogle()
    openApp('/login')
    await googleButton()
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')

    await act(() => vi.advanceTimersByTimeAsync(3 * NINE_MINUTES))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)

    // The user comes back to the tab: now the old nonce is over, and one new one is needed.
    visibility.mockReturnValue('visible')
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })

    await waitFor(() => expect(google.initialized).toHaveLength(2))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2)
    expect(await googleButton()).toBeVisible()
  })

  it('asks for no nonce after the user has left the login page', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const requests = googleBackend()
    fakeGoogle()
    openApp('/login')
    await googleButton()

    act(() => startSession(tokensFor('ben')))
    expect(await loggedIn()).toBeVisible()
    await act(() => vi.advanceTimersByTimeAsync(3 * NINE_MINUTES))
    act(() => {
      document.dispatchEvent(new Event('visibilitychange'))
    })

    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
  })

  it('does not fetch a short-lived nonce in a loop', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const requests = googleBackend((request) =>
      request.path === '/auth/google/nonce'
        ? json(200, { nonce: `n-${Math.random()}`, secret: 's', expires_in: 60 })
        : undefined,
    )
    fakeGoogle()
    openApp('/login')
    await googleButton()

    await act(() => vi.advanceTimersByTimeAsync(29_000))
    expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(1)
    await act(() => vi.advanceTimersByTimeAsync(2000))
    await waitFor(() => expect(sentTo(requests, '/auth/google/nonce')).toHaveLength(2))
  })
})
