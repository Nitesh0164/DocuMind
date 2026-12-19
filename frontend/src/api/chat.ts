import { ApiError, request, requestAndRead } from './client.ts'
import { readEvents } from './event-stream.ts'
import type {
  AgentOffer,
  ChatDone,
  ChatModelList,
  ChatStep,
  ErrorBody,
  ModelChoice,
  SavedChatList,
  SavedChatPage,
} from './types.ts'

// The server tries again by itself and then writes for up to a minute.
const ANSWER_TIMEOUT_MS = 300_000
/** The server may have finished the answer. We only know that we did not get all of it. */
export const ANSWER_INTERRUPTED = 'answer_interrupted'

/** Who answers, and what they may do. */
export interface AnswerChoice {
  model: ModelChoice
  /** True: the agent answers. It works in steps and may use tools. */
  agent: boolean
  /** True: the agent may search the public web once. Only the user can say so. */
  webSearch: boolean
}

export interface AnswerEvents {
  /** The next piece of the answer. */
  onText: (text: string) => void
  /** The agent has used a tool. A normal answer has no steps. */
  onStep: (step: ChatStep) => void
}

async function readAnswer(response: Response, events: AnswerEvents): Promise<ChatDone> {
  try {
    if (response.body) {
      for await (const { name, data } of readEvents(response.body)) {
        if (name === 'text') events.onText((JSON.parse(data) as { text: string }).text)
        else if (name === 'step') events.onStep(JSON.parse(data) as ChatStep)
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
 * Asks a question and tells `events` about each new piece of the answer.
 *
 * Every question costs money. So this never asks again by itself, whatever goes wrong.
 * That also means: if the chosen model fails, no other model is asked in its place, and
 * if the agent cannot answer, nobody answers without it.
 */
export function askQuestion(
  question: string,
  sessionId: string | null,
  { model, agent, webSearch }: AnswerChoice,
  signal: AbortSignal,
  events: AnswerEvents,
): Promise<ChatDone> {
  // A normal question is sent as it always was. The server takes a missing "agent" as no.
  const choice = agent ? { model, agent: true, web_search: webSearch } : { model }
  return requestAndRead(
    '/chat',
    {
      method: 'POST',
      json: { question, session_id: sessionId, ...choice },
      signal,
      timeoutMs: ANSWER_TIMEOUT_MS,
    },
    (response) => readAnswer(response, events),
  )
}

/** The models that can answer, the default first. Reading the list costs nothing. */
export function listModels(signal: AbortSignal): Promise<ChatModelList> {
  return request('/chat/models', { signal })
}

/** Says if a question can ask for the agent, and for the web search. It costs nothing. */
export function getAgentOffer(signal: AbortSignal): Promise<AgentOffer> {
  return request('/chat/agent', { signal })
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
