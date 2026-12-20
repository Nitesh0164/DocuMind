import { beforeEach, describe, expect, it, vi } from 'vitest'
import { apiError, deferred, fakeApi, json } from '@/test/fakeApi'
import { ApiError, request, requestPublic } from './client.ts'
import { getSessionState, logOut, startSession } from './session.ts'

const STORAGE_KEY = 'documind.refresh_token'

function logInAs(name: string): void {
  startSession({
    access_token: `${name}-old`,
    refresh_token: `${name}-refresh`,
    token_type: 'bearer',
    expires_in: 900,
  })
}

const newToken = () => json(200, { access_token: 'anna-new', token_type: 'bearer', expires_in: 900 })

describe('request', () => {
  beforeEach(() => logInAs('anna'))

  it('refreshes an expired token once for all parallel requests, and repeats them', async () => {
    const requests = fakeApi(({ path, token }) => {
      if (path === '/auth/refresh') return newToken()
      return token === 'anna-new' ? json(200, { path }) : apiError(401, 'not_authenticated')
    })

    const answers = await Promise.all([request('/a'), request('/b'), request('/c')])

    expect(answers).toEqual([{ path: '/a' }, { path: '/b' }, { path: '/c' }])
    const refreshes = requests.filter((sent) => sent.path === '/auth/refresh')
    expect(refreshes).toHaveLength(1)
    expect(refreshes[0]).toMatchObject({ token: null, body: { refresh_token: 'anna-refresh' } })
  })

  it('uses the new token if another request has refreshed it in the meantime', async () => {
    const slow = deferred<Response>()
    const requests = fakeApi(({ path, token }) => {
      if (path === '/auth/refresh') return newToken()
      if (token === 'anna-new') return json(200, 'ok')
      return path === '/slow' ? slow.promise : apiError(401, 'not_authenticated')
    })

    const slowRequest = request('/slow')
    await request('/fast')
    slow.resolve(apiError(401, 'not_authenticated'))

    await expect(slowRequest).resolves.toBe('ok')
    expect(requests.filter((sent) => sent.path === '/auth/refresh')).toHaveLength(1)
  })

  it('ends the login if the refresh token is refused', async () => {
    fakeApi(() => apiError(401, 'not_authenticated'))

    await expect(request('/a')).rejects.toBeInstanceOf(ApiError)

    expect(getSessionState()).toEqual({ session: null, expired: true })
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it.each([
    [503, 'rate_limit_unavailable'],
    [429, 'rate_limited'],
    [500, 'internal_error'],
  ])('keeps the login if the refresh fails only for now (%i)', async (status, code) => {
    let isRefusing = true
    const requests = fakeApi(({ path, token }) => {
      if (path === '/auth/refresh') return isRefusing ? apiError(status, code) : newToken()
      return token === 'anna-new' ? json(200, { path }) : apiError(401, 'not_authenticated')
    })

    await expect(request('/a')).rejects.toMatchObject({ status, code })

    // Still logged in, and the refresh was asked for once: no loop.
    expect(getSessionState().expired).toBe(false)
    expect(getSessionState().session).not.toBeNull()
    expect(sessionStorage.getItem(STORAGE_KEY)).toBe('anna-refresh')
    expect(requests.map((sent) => sent.path)).toEqual(['/a', '/auth/refresh'])

    isRefusing = false
    await expect(request('/a')).resolves.toEqual({ path: '/a' }) // and it works again later
  })

  it('can log out while the server refuses every refresh', async () => {
    const requests = fakeApi(({ path }) =>
      path === '/auth/refresh'
        ? apiError(503, 'rate_limit_unavailable')
        : apiError(401, 'not_authenticated'),
    )
    await expect(request('/a')).rejects.toMatchObject({ status: 503 })
    const sent = requests.length

    logOut()

    expect(getSessionState()).toEqual({ session: null, expired: false })
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
    expect(requests).toHaveLength(sent) // logging out needs no server
  })

  it('stops after one refresh if the new token is refused as well', async () => {
    const requests = fakeApi(({ path }) =>
      path === '/auth/refresh' ? newToken() : apiError(401, 'not_authenticated'),
    )

    await expect(request('/a')).rejects.toMatchObject({ status: 401 })

    expect(requests.map((sent) => sent.path)).toEqual(['/a', '/auth/refresh', '/a'])
    expect(getSessionState().session).toBeNull()
  })

  it.each([
    ['the server has a problem', () => apiError(503, 'database_unavailable')],
    ['the network is down', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('keeps the login if %s during the refresh', async (_, refreshAnswer) => {
    fakeApi(({ path }) =>
      path === '/auth/refresh' ? refreshAnswer() : apiError(401, 'not_authenticated'),
    )

    await expect(request('/a')).rejects.toBeInstanceOf(ApiError)

    expect(getSessionState().session).not.toBeNull()
    expect(sessionStorage.getItem(STORAGE_KEY)).toBe('anna-refresh')
  })

  it('does not log the user in again if a refresh ends after the logout', async () => {
    const refresh = deferred<Response>()
    fakeApi(({ path }) =>
      path === '/auth/refresh' ? refresh.promise : apiError(401, 'not_authenticated'),
    )
    const pending = request('/a')
    const oldSession = getSessionState().session
    await vi.waitFor(() => expect(oldSession?.refreshing).not.toBeNull())

    logOut()
    refresh.resolve(newToken())

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(getSessionState()).toEqual({ session: null, expired: false })
    expect(oldSession?.accessToken).toBeNull()
    expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it('never gives the data of one user to the next one', async () => {
    const annasData = deferred<Response>()
    fakeApi(({ token }) => (token === 'anna-old' ? annasData.promise : json(200, 'data of ben')))
    const annasRequest = request('/a')

    logOut()
    logInAs('ben')
    annasData.resolve(json(200, 'data of anna'))

    await expect(annasRequest).rejects.toMatchObject({ name: 'AbortError' })
    await expect(request('/a')).resolves.toBe('data of ben')
    expect(sessionStorage.getItem(STORAGE_KEY)).toBe('ben-refresh')
  })
})

describe('errors', () => {
  it('takes code, message and request ID from the backend', async () => {
    fakeApi(() => apiError(409, 'email_taken', 'This email is already registered'))

    await expect(requestPublic('/a')).rejects.toMatchObject({
      status: 409,
      code: 'email_taken',
      message: 'This email is already registered',
      requestId: 'request-1',
    })
  })

  it('explains an answer that is not from the backend', async () => {
    fakeApi(() => new Response('<h1>Bad gateway</h1>', { status: 502 }))

    await expect(requestPublic('/a')).rejects.toMatchObject({ status: 502, code: 'server_error' })
  })

  it('does not refresh after a wrong password', async () => {
    const requests = fakeApi(() => apiError(401, 'invalid_credentials'))

    await expect(requestPublic('/auth/login', { method: 'POST', json: {} })).rejects.toMatchObject({
      code: 'invalid_credentials',
    })
    expect(requests).toHaveLength(1)
  })
})
