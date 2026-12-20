// The only place that calls fetch(). Adds the token, and turns every problem into ApiError.

import { expireSession, getSessionState, type Session } from './session.ts'
import type { AccessToken, ErrorBody } from './types.ts'

const BASE_URL = `${import.meta.env.VITE_API_URL ?? ''}/api/v1`
const TIMEOUT_MS = 30_000

/** A request that did not work. `message` can be shown to the user. */
export class ApiError extends Error {
  override readonly name = 'ApiError'
  /** The HTTP status, or 0 if there was no answer at all. */
  readonly status: number
  readonly code: string
  /** Names the matching lines in the log of the backend. */
  readonly requestId: string | null

  constructor(status: number, code: string, message: string, requestId: string | null = null) {
    super(message)
    this.status = status
    this.code = code
    this.requestId = requestId
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'DELETE'
  /** Sent as JSON. */
  json?: unknown
  /** Sent as a form, for files. */
  form?: FormData
  signal?: AbortSignal
  timeoutMs?: number
}

/** For the few requests whose status says more than "it worked". */
export interface Answer<T> {
  status: number
  data: T
}

function isErrorBody(body: unknown): body is ErrorBody {
  return (
    typeof body === 'object' &&
    body !== null &&
    'code' in body &&
    typeof body.code === 'string' &&
    'message' in body &&
    typeof body.message === 'string'
  )
}

async function readError(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => null)
  if (isErrorBody(body)) {
    return new ApiError(response.status, body.code, body.message, body.request_id)
  }
  // Not from our backend, for example from a proxy that cannot reach it.
  return new ApiError(
    response.status,
    'server_error',
    'DocuMind is not available right now. Please try again in a moment.',
  )
}

async function readJson<T>(response: Response): Promise<Answer<T>> {
  return { status: response.status, data: (await response.json()) as T }
}

/** `read` gets a good answer. A problem while it reads is a problem of the request as well. */
async function send<R>(
  path: string,
  options: RequestOptions,
  read: (response: Response) => Promise<R>,
  token?: string,
): Promise<R> {
  const headers = new Headers()
  if (options.json !== undefined) headers.set('Content-Type', 'application/json')
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const timeout = AbortSignal.timeout(options.timeoutMs ?? TIMEOUT_MS)
  try {
    const response = await fetch(BASE_URL + path, {
      method: options.method ?? 'GET',
      headers,
      // The browser itself adds the Content-Type of a form.
      body: options.json === undefined ? options.form : JSON.stringify(options.json),
      signal: options.signal ? AbortSignal.any([options.signal, timeout]) : timeout,
    })
    if (!response.ok) throw await readError(response)
    const result = await read(response)
    options.signal?.throwIfAborted() // logged out while the answer arrived
    return result
  } catch (error) {
    if (error instanceof ApiError) throw error
    options.signal?.throwIfAborted() // cancelled on purpose: not a problem to show
    if (timeout.aborted) {
      throw new ApiError(0, 'timeout', 'DocuMind took too long to answer. Please try again.')
    }
    throw new ApiError(0, 'network_error', 'DocuMind cannot be reached. Check your connection.')
  }
}

/** For requests that need no login. */
export async function requestPublic<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return (await send(path, options, readJson<T>)).data
}

function isNotAuthenticated(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401
}

async function fetchAccessToken(session: Session): Promise<string> {
  try {
    const { data } = await send(
      '/auth/refresh',
      {
        method: 'POST',
        json: { refresh_token: session.refreshToken },
        signal: session.signal,
      },
      readJson<AccessToken>,
    )
    session.accessToken = data.access_token
    return data.access_token
  } catch (error) {
    // Only a clear "no" ends the login. If the network or the server is down, the token is
    // still good, and the user can try again.
    if (isNotAuthenticated(error)) expireSession(session)
    throw error
  }
}

/** Gets a new access token. Requests that need one at the same time share one refresh. */
function refresh(session: Session): Promise<string> {
  session.refreshing ??= fetchAccessToken(session).finally(() => {
    session.refreshing = null
  })
  return session.refreshing
}

/**
 * For requests of the logged-in user. Refreshes the access token if it has expired.
 *
 * A request is sent a second time only after a 401. The server checks the login before
 * anything else, so it has not done (or charged) anything then.
 */
export async function requestAndRead<R>(
  path: string,
  options: RequestOptions,
  read: (response: Response) => Promise<R>,
): Promise<R> {
  const { session } = getSessionState()
  if (!session) throw new ApiError(401, 'not_authenticated', 'Please log in.')

  const signal = options.signal ? AbortSignal.any([options.signal, session.signal]) : session.signal
  const sendWith = (token: string) => send(path, { ...options, signal }, read, token)

  const token = session.accessToken ?? (await refresh(session))
  try {
    return await sendWith(token)
  } catch (error) {
    if (!isNotAuthenticated(error)) throw error
  }

  // Another request may have brought a new token while this one was on its way.
  const isStillOld = session.accessToken === null || session.accessToken === token
  const newToken = isStillOld ? await refresh(session) : session.accessToken
  try {
    return await sendWith(newToken ?? '')
  } catch (error) {
    if (isNotAuthenticated(error)) expireSession(session) // once is enough: never loop
    throw error
  }
}

export function requestAnswer<T>(path: string, options: RequestOptions = {}): Promise<Answer<T>> {
  return requestAndRead(path, options, readJson<T>)
}

/** Like `requestAnswer`, but returns only the data. */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return (await requestAnswer<T>(path, options)).data
}

/** The question for one page of a list. `cursor` is the `next_cursor` of the page before. */
export function pageQuery(limit: number, cursor: string | null): string {
  const query = new URLSearchParams({ limit: String(limit) })
  if (cursor) query.set('cursor', cursor)
  return query.toString()
}
