import { QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import { startSession } from '@/api/session'
import { AuthProvider } from '@/features/auth/AuthProvider'
import { createQueryClient } from '@/lib/queryClient'
import { apiError, deferred, fakeApi, json, type FakeRequest } from '@/test/fakeApi'
import App from './App.tsx'

const PASSWORD = 'correct horse battery'

function tokensFor(name: string) {
  return {
    access_token: name,
    refresh_token: `${name}-refresh`,
    token_type: 'bearer' as const,
    expires_in: 900,
  }
}

/** A backend in which everything works. The access token is the name of the user. */
function workingBackend({ path, token, body }: FakeRequest): Response {
  if (path === '/auth/me') {
    return json(200, { id: '1', email: `${token}@example.com`, role: 'user', created_at: '' })
  }
  const { email } = body as { email: string }
  if (path === '/auth/register') return json(201, { id: '1', email, role: 'user', created_at: '' })
  return json(200, tokensFor(email.replace('@example.com', '')))
}

function openApp(path = '/') {
  render(
    <QueryClientProvider client={createQueryClient()}>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  )
  return userEvent.setup()
}

const emailField = () => screen.getByLabelText('Email')
const passwordField = () => screen.getByLabelText('Password')
const loggedIn = () => screen.findByRole('heading', { name: 'You are logged in' })

describe('login', () => {
  it('sends visitors to the login page, and opens the app after the login', async () => {
    fakeApi(workingBackend)
    const user = openApp('/')
    expect(screen.getByRole('heading', { level: 1, name: 'Log in' })).toBeVisible()

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), `${PASSWORD}{Enter}`)

    expect(await loggedIn()).toBeVisible()
    expect(document.title).toBe('Home – DocuMind')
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

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), PASSWORD)
    await user.click(screen.getByRole('button', { name: 'Create account' }))

    expect(await loggedIn()).toBeVisible()
    expect(requests.map((sent) => sent.path)).toEqual(['/auth/register', '/auth/login', '/auth/me'])
  })

  it('refuses a short password', async () => {
    const requests = fakeApi(workingBackend)
    const user = openApp('/register')
    expect(passwordField()).toHaveAccessibleDescription('At least 12 characters.')

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), 'short{Enter}')

    expect(passwordField()).toHaveFocus()
    expect(passwordField()).toHaveAccessibleDescription('Use at least 12 characters.')
    expect(requests).toHaveLength(0)
  })

  it.each([
    [409, 'email_taken', 'This email is already registered', 'This email is already registered.'],
    [422, 'validation_error', 'body.email: value is not valid', /Enter a valid email address/],
  ])('shows a problem with the email (%i) at its field', async (status, code, message, shown) => {
    fakeApi(() => apiError(status, code, message))
    const user = openApp('/register')

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), `${PASSWORD}{Enter}`)

    expect(await screen.findByText(shown)).toBeVisible()
    expect(emailField()).toHaveFocus()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('sends the user to the login page if only the automatic login fails', async () => {
    fakeApi((sent) =>
      sent.path === '/auth/login' ? apiError(503, 'unavailable') : workingBackend(sent),
    )
    const user = openApp('/register')

    await user.type(emailField(), 'anna@example.com')
    await user.type(passwordField(), `${PASSWORD}{Enter}`)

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
    expect(screen.getAllByText('anna@example.com')).not.toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Log out' }))
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeVisible()
    expect(screen.queryByText(/session has ended/)).not.toBeInTheDocument()
    expect(sessionStorage).toHaveLength(0)

    await user.type(emailField(), 'ben@example.com')
    await user.type(passwordField(), `${PASSWORD}{Enter}`)
    await loggedIn()
    expect(screen.getAllByText('ben@example.com')).not.toHaveLength(0)
    expect(screen.queryByText('anna@example.com')).not.toBeInTheDocument()
  })

  it('explains why an expired login leads to the login page', async () => {
    fakeApi(() => apiError(401, 'not_authenticated'))
    startSession(tokensFor('anna'))
    openApp('/')

    expect(await screen.findByText('Your session has ended. Please log in again.')).toBeVisible()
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
