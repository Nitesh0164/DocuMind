import { ApiError, request, requestAndRead } from './client.ts'
import { readEvents } from './event-stream.ts'
import type {
  ChatDone,
  ChatModelList,
  ErrorBody,
  ModelChoice,
  SavedChatList,
  SavedChatPage,
} from './types.ts'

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
 * That also means: if the chosen model fails, no other model is asked in its place.
 */
export function askQuestion(
  question: string,
  sessionId: string | null,
  model: ModelChoice,
  signal: AbortSignal,
  onText: (text: string) => void,
): Promise<ChatDone> {
  return requestAndRead(
    '/chat',
    {
      method: 'POST',
      json: { question, session_id: sessionId, model },
      signal,
      timeoutMs: ANSWER_TIMEOUT_MS,
    },
    (response) => readAnswer(response, onText),
  )
}

/** The models that can answer, the default first. Reading the list costs nothing. */
export function listModels(signal: AbortSignal): Promise<ChatModelList> {
  return request('/chat/models', { signal })
}

const CHATS_PER_PAGE = 20
const MESSAGES_PER_PAGE = 20 // ten questions and their answers

function pageQuery(limit: number, cursor: string | null): string {
  const query = new URLSearchParams({ limit: String(limit) })
  if (cursor) query.set('cursor', cursor)
  return query.toString()
}

/** The last used chats first. `cursor` is the `next_cursor` of the page before. */
export function listChats(cursor: string | null, signal: AbortSignal): Promise<SavedChatList> {
  return request(`/chat/sessions?${pageQuery(CHATS_PER_PAGE, cursor)}`, { signal })
}

/** A chat with its newest messages. `cursor` gives those before them. */
export function getChat(
  chatId: string,
  cursor: string | null,
  signal: AbortSignal,
): Promise<SavedChatPage> {
  const path = `/chat/sessions/${encodeURIComponent(chatId)}`
  return request(`${path}?${pageQuery(MESSAGES_PER_PAGE, cursor)}`, { signal })
}
