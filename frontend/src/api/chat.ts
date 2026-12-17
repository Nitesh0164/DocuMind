import { ApiError, requestAndRead } from './client.ts'
import { readEvents } from './event-stream.ts'
import type { ChatDone, ErrorBody } from './types.ts'

// The server tries again by itself and then writes for up to a minute.
const ANSWER_TIMEOUT_MS = 300_000
/** The server may have finished the answer. We only know that we did not get all of it. */
export const ANSWER_INTERRUPTED = 'answer_interrupted'

async function readAnswer(response: Response, onText: (text: string) => void): Promise<ChatDone> {
  try {
    if (response.body) {
      for await (const { name, data } of readEvents(response.body)) {
        if (name === 'text') onText((JSON.parse(data) as { text: string }).text)
        else if (name === 'done') return JSON.parse(data) as ChatDone
        else if (name === 'error') {
          const { code, message, request_id } = JSON.parse(data) as ErrorBody
          throw new ApiError(0, code, message, request_id)
        }
      }
    }
  } catch (error) {
    if (error instanceof ApiError) throw error
  }
  throw new ApiError(
    0,
    ANSWER_INTERRUPTED,
    'The connection was lost before the answer was complete.',
  )
}

/**
 * Asks a question and calls `onText` with each new piece of the answer.
 *
 * Every question costs money. So this never asks again by itself, whatever goes wrong.
 */
export function askQuestion(
  question: string,
  sessionId: string | null,
  signal: AbortSignal,
  onText: (text: string) => void,
): Promise<ChatDone> {
  return requestAndRead(
    '/chat',
    {
      method: 'POST',
      json: { question, session_id: sessionId },
      signal,
      timeoutMs: ANSWER_TIMEOUT_MS,
    },
    (response) => readAnswer(response, onText),
  )
}
