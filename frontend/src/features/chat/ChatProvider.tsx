import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ANSWER_INTERRUPTED, askQuestion } from '@/api/chat'
import { ApiError } from '@/api/client'
import { ChatContext, type Exchange } from './chat-context.ts'
import { canBeAsked } from './question.ts'

function explain(error: unknown, hasText: boolean): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Please try again later.'
  // The server writes whole sentences, but ends only some of them with a full stop.
  const message = /[.!?]$/.test(error.message) ? error.message : `${error.message}.`
  if (error.code === ANSWER_INTERRUPTED) {
    return `${message} It may have been saved and charged all the same.`
  }
  return hasText ? `${message} The text above is incomplete and was not saved.` : message
}

/** Holds the conversation. It is above the pages, so an answer continues on every page. */
export function ChatProvider({ children }: { children: ReactNode }) {
  const [exchanges, setExchanges] = useState<Exchange[]>([])
  const [conversation, setConversation] = useState(1)
  const [draft, setDraft] = useState('')
  const sessionId = useRef<string | null>(null)
  const nextId = useRef(1)
  /** The answer that is written right now. */
  const running = useRef<AbortController | null>(null)

  useEffect(() => () => running.current?.abort(), []) // after a logout, nobody reads it

  async function ask(): Promise<void> {
    const question = draft.trim()
    if (running.current || !canBeAsked(question)) return
    const controller = new AbortController()
    running.current = controller
    const id = nextId.current++
    let answer = ''
    const change = (changes: Partial<Exchange>) =>
      setExchanges((all) => all.map((one) => (one.id === id ? { ...one, ...changes } : one)))

    setDraft('')
    setExchanges((all) => [
      ...all,
      { id, question, askedAt: new Date(), answer, status: 'running' },
    ])
    const startedAt = performance.now()
    try {
      const done = await askQuestion(question, sessionId.current, controller.signal, (text) => {
        answer += text
        change({ answer })
      })
      sessionId.current = done.session_id
      change({
        status: 'done',
        result: {
          answeredAt: new Date(),
          latencyMs: performance.now() - startedAt,
          refused: done.refused,
          sources: done.sources,
          costUsd: done.cost_usd,
          isEstimate: done.cost_is_estimate,
        },
      })
    } catch (error) {
      if (controller.signal.aborted) change({ status: 'stopped' })
      else change({ status: 'failed', problem: explain(error, answer !== '') })
      // The user decides if it is asked again. Keep what they have typed in the meantime.
      setDraft((current) => current || question)
    } finally {
      running.current = null
    }
  }

  function startNew(): void {
    if (running.current) return
    sessionId.current = null
    setExchanges([])
    setDraft('')
    setConversation((current) => current + 1)
  }

  return (
    <ChatContext.Provider
      value={{
        exchanges,
        conversation,
        isAnswering: exchanges.at(-1)?.status === 'running',
        draft,
        setDraft,
        ask: () => void ask(),
        stop: () => running.current?.abort(),
        startNew,
      }}
    >
      {children}
    </ChatContext.Provider>
  )
}
