import { vi } from 'vitest'

export interface FakeRequest {
  method: string
  path: string
  token: string | null
  body: unknown
}

type Answer = Response | Promise<Response>

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status })
}

export function apiError(status: number, code: string, message = 'A message'): Response {
  return json(status, { code, message, request_id: 'request-1' })
}

/** Like the real one: cancelling also ends an answer that is still arriving. */
function endWith(response: Response, signal?: AbortSignal | null): Response {
  if (!response.body || !signal) return response
  const body = response.body.pipeThrough(new TransformStream(), { signal })
  return new Response(body, { status: response.status })
}

/** Replaces fetch(). Returns the list of requests, which grows while the test runs. */
export function fakeApi(answer: (request: FakeRequest) => Answer): FakeRequest[] {
  const requests: FakeRequest[] = []
  vi.stubGlobal('fetch', (url: string, init: RequestInit) => {
    const request: FakeRequest = {
      method: init.method ?? 'GET',
      path: url.replace('/api/v1', ''),
      token: new Headers(init.headers).get('Authorization')?.replace('Bearer ', '') ?? null,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : (init.body ?? null),
    }
    requests.push(request)
    // Like the real one: a cancelled request fails, even if the answer is on its way.
    return new Promise<Response>((resolve, reject) => {
      const cancel = () => reject(init.signal?.reason)
      if (init.signal?.aborted) return cancel()
      init.signal?.addEventListener('abort', cancel)
      Promise.resolve(answer(request))
        .then((response) => endWith(response, init.signal))
        .then(resolve, reject)
    })
  })
  return requests
}

/** A promise that the test finishes by hand, to decide what happens first. */
export function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => {
    resolve = done
  })
  return { promise, resolve }
}
