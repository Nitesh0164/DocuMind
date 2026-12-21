import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { startSession } from '@/api/session'
import type { UserDocument } from '@/api/types'
import { openApp, tokensFor, userNamed, workingBackend } from '@/test/app'
import { apiError, fakeApi, json, type FakeRequest } from '@/test/fakeApi'

const HINT = 'The demo account cannot upload or delete documents.'
const REPORT: UserDocument = {
  id: 'report.pdf',
  filename: 'report.pdf',
  type: 'pdf',
  size_bytes: 1_500_000,
  status: 'ready',
  error_message: null,
  created_at: '2026-12-17T10:00:00Z',
  updated_at: '2026-12-17T10:00:00Z',
}

const loginPage = () => screen.findByRole('heading', { level: 1, name: 'Welcome back' })
const mainList = () => screen.findByRole('list', { name: 'Your documents' })

/** A server that says whether new accounts can be made. undefined: an older server. */
function serverWith(registration: boolean | undefined) {
  return fakeApi(
    (request) =>
      request.path === '/auth/providers'
        ? json(200, { google: null, registration })
        : workingBackend(request),
    { providers: true },
  )
}

describe('a server on which only the owner makes accounts', () => {
  it('says so on the login page, and offers no link to the form', async () => {
    serverWith(false)
    openApp('/login')

    expect(await screen.findByText('New accounts cannot be made on this server.')).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Create an account' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log in' })).toBeVisible() // the login stays
  })

  it('leads the address of the form to the login page', async () => {
    const requests = serverWith(false)
    openApp('/register')

    expect(await loginPage()).toBeVisible()
    expect(screen.queryByLabelText('Confirm password')).not.toBeInTheDocument()
    expect(requests.some(({ path }) => path === '/auth/register')).toBe(false)
  })

  it('shows the refusal of the server if the form was sent before the page knew', async () => {
    // No answer to "what do you offer?", so the form is there as always.
    fakeApi(
      ({ path }) =>
        path === '/auth/providers'
          ? new Promise<Response>(() => {})
          : apiError(403, 'registration_closed', 'New accounts cannot be made on this server.'),
      { providers: true },
    )
    const user = openApp('/register')
    await user.type(screen.getByLabelText('Full name'), 'Anna Muster')
    await user.type(screen.getByLabelText('Work email'), 'anna@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct horse battery')
    await user.type(screen.getByLabelText('Confirm password'), 'correct horse battery{Enter}')

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'New accounts cannot be made on this server.',
    )
  })
})

it.each([true, undefined])(
  'keeps the link and the form on a server that takes new accounts (%s)',
  async (registration) => {
    serverWith(registration)
    const user = openApp('/login')

    await user.click(await screen.findByRole('link', { name: 'Create an account' }))

    expect(await screen.findByLabelText('Confirm password')).toBeVisible()
    expect(screen.queryByText('New accounts cannot be made on this server.')).toBeNull()
  },
)

/** Logged in as the account with this role. It has one document. */
function backendFor(role: 'user' | 'admin' | 'demo', documents = [REPORT]): FakeRequest[] {
  startSession(tokensFor('anna'))
  return fakeApi((request) => {
    if (request.path === '/auth/me') return json(200, { ...userNamed('anna'), role })
    if (request.path.startsWith('/documents?')) {
      return json(200, { items: documents, next_cursor: null, total: documents.length })
    }
    return workingBackend(request)
  })
}

const changes = (requests: FakeRequest[]) =>
  requests.filter(({ method, path }) => method !== 'GET' && path.startsWith('/documents'))

describe('a demo account', () => {
  it('reads its documents, and is told why it cannot upload or delete', async () => {
    const requests = backendFor('demo')
    const user = openApp('/documents')

    expect(await within(await mainList()).findByText('report.pdf')).toBeVisible()
    expect(screen.getByText(/This is a demo account\./)).toHaveTextContent(
      'Uploading and deleting are switched off.',
    )
    expect(screen.queryByRole('button', { name: 'Choose files' })).not.toBeInTheDocument()

    const remove = screen.getByRole('button', { name: 'Delete report.pdf' })
    expect(remove).toHaveAttribute('aria-disabled', 'true')
    expect(remove).toHaveAttribute('title', HINT)
    await user.click(remove)

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(changes(requests)).toEqual([])
  })

  it('takes no file: not from the buttons, and not when one is dropped on the page', async () => {
    const requests = backendFor('demo')
    const user = openApp('/')
    const picker = vi.spyOn(HTMLInputElement.prototype, 'click')

    const attach = await screen.findByRole('button', { name: 'Upload files' })
    const inMenu = screen.getByRole('button', { name: 'Upload Documents' })
    for (const button of [attach, inMenu]) {
      expect(button).toHaveAttribute('aria-disabled', 'true')
      expect(button).toHaveAttribute('title', HINT)
      await user.click(button)
    }
    expect(picker).not.toHaveBeenCalled()

    const files = { types: ['Files'], files: [new File(['%PDF-1.7'], 'mine.pdf')] }
    // Still caught, or the browser would open the file in place of the app.
    expect(fireEvent.dragOver(document.body, { dataTransfer: files })).toBe(false)
    expect(fireEvent.drop(document.body, { dataTransfer: files })).toBe(false)

    await waitFor(() => expect(screen.getByText(HINT)).toHaveAttribute('role', 'status'))
    expect(screen.queryByText('mine.pdf')).not.toBeInTheDocument()
    expect(changes(requests)).toEqual([])
    picker.mockRestore()
  })

  it('can still ask questions', async () => {
    backendFor('demo')
    openApp('/')

    expect(await screen.findByText('What do you want to know?')).toBeVisible()
    expect(screen.getByRole('textbox')).toBeEnabled()
  })

  it('is not asked to upload when the owner has added no documents yet', async () => {
    backendFor('demo', [])
    const user = openApp('/')

    expect(await screen.findByText('No documents yet')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Choose files' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Documents' }))
    expect(
      await screen.findByText('The owner of this demo has not added any yet.'),
    ).toBeVisible()
  })
})

it.each(['user', 'admin'] as const)(
  'leaves upload and delete to a normal account (%s)',
  async (role) => {
    backendFor(role)
    const user = openApp('/documents')
    const picker = vi.spyOn(HTMLInputElement.prototype, 'click')

    await within(await mainList()).findByText('report.pdf')
    expect(screen.queryByText(/This is a demo account\./)).not.toBeInTheDocument()
    const remove = screen.getByRole('button', { name: 'Delete report.pdf' })
    expect(remove).not.toHaveAttribute('aria-disabled', 'true')
    expect(remove).toHaveAttribute('title', 'Delete')
    for (const name of ['Choose files', 'Upload Documents']) {
      const button = screen.getByRole('button', { name })
      expect(button).not.toHaveAttribute('aria-disabled', 'true')
      await user.click(button)
    }
    expect(picker).toHaveBeenCalledTimes(2)

    await user.click(remove)
    expect(await screen.findByRole('alertdialog')).toBeVisible()
    picker.mockRestore()
  },
)
