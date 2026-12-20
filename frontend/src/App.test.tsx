import { screen, waitFor } from '@testing-library/react'
import type { UserEvent } from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { startSession } from '@/api/session'
import { openApp, tokensFor, userNamed, workingBackend } from '@/test/app'
import { apiError, deferred, fakeApi, json } from '@/test/fakeApi'

const PASSWORD = 'correct horse battery'

const nameField = () => screen.getByLabelText('Full name')
const emailField = () => screen.getByLabelText(/^(Work email|Email)$/)
const passwordField = () => screen.getByLabelText('Password')
const confirmationField = () => screen.getByLabelText('Confirm password')
const loggedIn = () => screen.findByRole('heading', { level: 1, name: 'New Chat' })

async function fillRegistration(user: UserEvent, changes: { confirmation?: string } = {}) {
  await user.type(nameField(), ' anna Muster ')
  await user.type(emailField(), 'anna@example.com')
  await user.type(passwordField(), PASSWORD)
  await user.type(confirmationField(), changes.confirmation ?? PASSWORD)
}

describe('login', () => {
  it('sends visitors to the login page, and opens the app after the login', async () => {
    fakeApi(workingBackend)
    const user = openApp('/')
    expect(screen.getByRole('heading', { level: 1, name: 'Welcome back' })).toBeVisible()

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), `${PASSWORD}{Enter}`)

    expect(await loggedIn()).toBeVisible()
    // The title is set in an effect. React can run it after the page is on the screen.
    await waitFor(() => expect(document.title).toBe('Chat – DocuMind'))
  })

  it('shows the answer of the server to a wrong password and keeps the input', async () => {
    fakeApi(() => apiError(401, 'invalid_credentials', 'Email or password is incorrect'))
    const user = openApp('/login')

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), 'wrong')
    await user.click(screen.getByRole('button', { name: 'Log in' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Email or password is incorrect')
    expect(emailField()).toHaveValue('anna@example.com')
  })

  it.each([
    [429, 'rate_limited', 'Too many requests. Please try again in 42 seconds.'],
    [503, 'rate_limit_unavailable', 'DocuMind is not available right now. Please try again.'],
  ])(
    'shows a refusal of the rate limit (%i) and does not send the login again',
    async (...answer) => {
      const sent = fakeApi(() => apiError(...answer))
      const user = openApp('/login')

      await user.type(emailField(), 'anna@example.com')
      await user.type(passwordField(), 'correct horse')
      await user.click(screen.getByRole('button', { name: 'Log in' }))

      expect(await screen.findByRole('alert')).toHaveTextContent(answer[2])
      expect(sent.filter((request) => request.path === '/auth/login')).toHaveLength(1)
      expect(screen.getByRole('button', { name: 'Log in' })).toBeEnabled() // for the next try
    },
  )

  it('finds missing input without asking the server, and moves the focus there', async () => {
    const requests = fakeApi(workingBackend)
    const user = openApp('/login')

    await user.click(screen.getByRole('button', { name: 'Log in' }))

    expect(emailField()).toHaveFocus()
    expect(emailField()).toBeInvalid()
    expect(emailField()).toHaveAccessibleDescription('Enter your email address.')
    expect(passwordField()).toHaveAccessibleDescription('Enter your password.')
    expect(requests).toHaveLength(0)
  })

  it('sends a double click only once', async () => {
    const answer = deferred<Response>()
    const requests = fakeApi(() => answer.promise)
    const user = openApp('/login')
    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), PASSWORD)

    await user.dblClick(screen.getByRole('button', { name: 'Log in' }))

    expect(screen.getByRole('button', { name: 'Logging in…' })).toHaveFocus()
    expect(requests).toHaveLength(1)
  })

  it('can show the password', async () => {
    const user = openApp('/login')
    expect(passwordField()).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: 'Show password' }))
    expect(passwordField()).toHaveAttribute('type', 'text')
  })
})

describe('registration', () => {
  it('creates the account and logs the user in', async () => {
    const requests = fakeApi(workingBackend)
    const user = openApp('/login')
    await user.click(screen.getByRole('link', { name: 'Create an account' }))

    await fillRegistration(user)
    await user.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await loggedIn()).toBeVisible()
    expect(screen.getByRole('banner')).toHaveTextContent('AManna Muster')
    expect(requests.map((sent) => sent.path)).toEqual([
      '/auth/register',
      '/auth/login',
      '/auth/me',
      '/documents?limit=20',
      '/chat/sessions?limit=20',
      '/chat/models',
      '/chat/agent',
    ])
    // The second password is missing here on purpose: only the browser checks it.
    expect(requests[0]?.body).toEqual({
      full_name: 'anna Muster',
      email: 'anna@example.com',
      password: PASSWORD,
    })
  })

  it('refuses a short password', async () => {
    const requests = fakeApi(workingBackend)
    const user = openApp('/register')
    expect(passwordField()).toHaveAccessibleDescription(/^Use 9\+ characters/)

    await user.type(nameField(), 'Anna Muster')
    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), '12345678{Enter}')

    expect(passwordField()).toHaveFocus()
    expect(passwordField()).toHaveAccessibleDescription('Use at least 9 characters.')
    expect(requests).toHaveLength(0)
  })

  it('finds everything that is missing and starts with the name', async () => {
    const requests = fakeApi(workingBackend)
    const user = openApp('/register')

    await user.click(screen.getByRole('button', { name: 'Create account' }))

    expect(nameField()).toHaveFocus()
    expect(nameField()).toHaveAccessibleDescription('Enter your full name.')
    expect(confirmationField()).toHaveAccessibleDescription('Enter your password again.')
    expect(requests).toHaveLength(0)
  })

  it('notices that the two passwords are different', async () => {
    const requests = fakeApi(workingBackend)
    const user = openApp('/register')
    await fillRegistration(user, { confirmation: 'correct horse batterY' })

    await user.click(screen.getByRole('button', { name: 'Create account' }))

    expect(confirmationField()).toHaveFocus()
    expect(confirmationField()).toHaveAccessibleDescription('The passwords do not match.')
    expect(requests).toHaveLength(0)
  })

  it('warns about a password that is easy to guess, but accepts it', async () => {
    fakeApi(workingBackend)
    const user = openApp('/register')
    await user.type(nameField(), 'Anna Muster')
    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), 'password1234')
    expect(screen.getByRole('status')).toHaveTextContent('Password strength: Easy to guess')

    await user.type(confirmationField(), 'password1234{Enter}')

    expect(await loggedIn()).toBeVisible()
  })

  it.each([
    [409, 'email_taken', 'This email is already registered', 'This email is already registered.'],
    [422, 'validation_error', 'body.email: value is not valid', /Enter a valid email address/],
  ])('shows a problem with the email (%i) at its field', async (status, code, message, shown) => {
    fakeApi(() => apiError(status, code, message))
    const user = openApp('/register')

    await fillRegistration(user)
    await user.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await screen.findByText(shown)).toBeVisible()
    expect(emailField()).toHaveFocus()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('sends the user to the login page if only the automatic login fails', async () => {
    fakeApi((sent) =>
      sent.path === '/auth/login' ? apiError(503, 'unavailable') : workingBackend(sent),
    )
    const user = openApp('/register')

    await fillRegistration(user)
    await user.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await screen.findByText('Your account is ready. Please log in.')).toBeVisible()
    expect(emailField()).toHaveValue('anna@example.com')
  })
})

describe('session', () => {
  it('shows nothing of the old user to the next one', async () => {
    fakeApi(workingBackend)
    startSession(tokensFor('anna'))
    const user = openApp('/')
    await loggedIn()

    await user.click(screen.getByRole('button', { name: 'anna Muster' }))
    expect(screen.getByText('anna@example.com')).toBeVisible()
    await user.click(screen.getByRole('menuitem', { name: 'Log out' }))
    expect(await screen.findByRole('heading', { name: 'Welcome back' })).toBeVisible()
    expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument()
    expect(sessionStorage).toHaveLength(0)

    await user.type(emailField(), 'ben@example.com')
    await user.type(passwordField(), `${PASSWORD}{Enter}`)
    await loggedIn()
    expect(screen.getByRole('button', { name: 'ben Muster' })).toBeVisible()
    expect(screen.queryByText(/anna/)).not.toBeInTheDocument()
  })

  it('shows the email of an old account that has no name', async () => {
    fakeApi((sent) =>
      sent.path === '/auth/me'
        ? json(200, { ...userNamed('anna'), full_name: null })
        : workingBackend(sent),
    )
    startSession(tokensFor('anna'))
    openApp('/')
    await loggedIn()

    expect(screen.getByRole('banner')).toHaveTextContent('Aanna@example.com')
  })

  it('explains why an expired login leads to the login page', async () => {
    fakeApi(() => apiError(401, 'not_authenticated'))
    startSession(tokensFor('anna'))
    openApp('/')

    expect(await screen.findByText('Your session has ended. Please log in again.')).toBeVisible()
  })

  it('keeps the login when a new access token is refused for now, and asks only once', async () => {
    let isRefusing = true
    const message = 'DocuMind is not available right now. Please try again in a moment.'
    const requests = fakeApi((sent) => {
      if (!isRefusing) return workingBackend(sent)
      return sent.path === '/auth/refresh'
        ? apiError(503, 'rate_limit_unavailable', message)
        : apiError(401, 'not_authenticated') // the access token has expired
    })
    startSession(tokensFor('anna'))
    const user = openApp('/')

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    // Not sent to the login page, not logged out, and no second try by itself.
    expect(screen.queryByRole('heading', { name: 'Welcome back' })).not.toBeInTheDocument()
    expect(sessionStorage).toHaveLength(1)
    expect(requests.filter((sent) => sent.path === '/auth/refresh')).toHaveLength(1)

    isRefusing = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))

    expect(await loggedIn()).toBeVisible()
  })

  it('lets the user log out while the server refuses new access tokens', async () => {
    fakeApi((sent) =>
      sent.path === '/auth/refresh'
        ? apiError(503, 'rate_limit_unavailable')
        : apiError(401, 'not_authenticated'),
    )
    startSession(tokensFor('anna'))
    const user = openApp('/')
    await screen.findByRole('alert')

    await user.click(screen.getByRole('button', { name: 'Log out' }))

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).toBeVisible()
    expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument()
    expect(sessionStorage).toHaveLength(0)
  })

  it('offers another try if the server gives no useful answer', async () => {
    let isBroken = true
    fakeApi((sent) => (isBroken ? apiError(400, 'odd') : workingBackend(sent)))
    startSession(tokensFor('anna'))
    const user = openApp('/')
    await screen.findByRole('alert')

    isBroken = false
    await user.click(screen.getByRole('button', { name: 'Try again' }))

    expect(await loggedIn()).toBeVisible()
  })
})

it('has a page for unknown addresses', () => {
  openApp('/nothing-here')
  expect(screen.getByRole('heading', { name: 'This page does not exist' })).toBeVisible()
})
