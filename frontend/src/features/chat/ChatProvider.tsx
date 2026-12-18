import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ANSWER_INTERRUPTED, askQuestion } from '@/api/chat'
import { ApiError } from '@/api/client'
import type { ModelChoice } from '@/api/types'
import { ChatContext, type CurrentChat, type Exchange } from './chat-context.ts'
import { canBeAsked } from './question.ts'
import { chatKey, CHATS_KEY, useChatModels } from './useChats.ts'

function explain(error: unknown, hasText: boolean): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Please try again later.'
  // The server writes whole sentences, but ends only some of them with a full stop.
  const message = /[.!?]$/.test(error.message) ? error.message : `${error.message}.`
  if (error.code === ANSWER_INTERRUPTED) {
    return `${message} It may have been saved and charged all the same.`
  }
  return hasText ? `${message} The text above is incomplete and was not saved.` : message
}

function newChat(number: number): CurrentChat {
  return { key: `new-${number}`, chatId: null, isNew: true, exchanges: [] }
}

function savedChat(chatId: string): CurrentChat {
  return { key: chatId, chatId, isNew: false, exchanges: [] }
}

/** Holds the current chat. It is above the pages, so an answer continues on every page. */
export function ChatProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [current, setCurrent] = useState(() => newChat(0))
  const [draft, setDraft] = useState('')
  const models = useChatModels().data?.items ?? []
  const [wanted, setModel] = useState<ModelChoice>('default')
  // Never send a choice that the server does not offer (any more): it would only refuse it.
  const model = models.some(({ id }) => id === wanted) ? wanted : 'default'
  const nextNumber = useRef(1)
  /** The answer that is written right now. */
  const running = useRef<AbortController | null>(null)

  useEffect(() => () => running.current?.abort(), []) // after a logout, nobody reads it

  const open = useCallback((chatId: string) => {
    if (running.current) return
    setCurrent((chat) => (chat.chatId === chatId ? chat : savedChat(chatId)))
  }, [])

  async function ask(chatId: string | null): Promise<void> {
    const question = draft.trim()
    if (running.current || !canBeAsked(question)) return
    const controller = new AbortController()
    running.current = controller
    const id = `live-${nextNumber.current++}`
    let answer = ''
    const change = (changes: Partial<Exchange>, chatChanges: Partial<CurrentChat> = {}) =>
      setCurrent((chat) => ({
        ...chat,
        ...chatChanges,
        exchanges: chat.exchanges.map((one) => (one.id === id ? { ...one, ...changes } : one)),
      }))

    setDraft('')
    setCurrent((chat) => {
      const target = chatId === null || chat.chatId === chatId ? chat : savedChat(chatId)
      const exchange: Exchange = { id, question, askedAt: new Date(), answer, status: 'running' }
      return { ...target, exchanges: [...target.exchanges, exchange] }
    })
    const startedAt = performance.now()
    try {
      const done = await askQuestion(question, chatId, model, controller.signal, (text) => {
        answer += text
        change({ answer })
      })
      const result: Exchange['result'] = {
        messageId: done.message_id,
        answeredAt: new Date(),
        refused: done.refused,
        sources: done.sources,
        model: done.model,
        metrics: {
          latencyMs: performance.now() - startedAt,
          costUsd: done.cost_usd,
          isEstimate: done.cost_is_estimate,
        },
      }
      change({ status: 'done', result }, { chatId: done.session_id })
    } catch (error) {
      if (controller.signal.aborted) change({ status: 'stopped' })
      else change({ status: 'failed', problem: explain(error, answer !== '') })
      // The user decides if it is asked again. Keep what they have typed in the meantime.
      setDraft((text) => text || question)
    } finally {
      running.current = null
      // Also after a problem: the answer may have been saved before the connection was lost.
      // Reading costs nothing. This chat is on the screen already, so it can wait.
      void queryClient.invalidateQueries({ queryKey: CHATS_KEY })
      void queryClient.invalidateQueries({ queryKey: chatKey(chatId), refetchType: 'none' })
    }
  }

  function startNew(): void {
    if (running.current) return
    setCurrent(newChat(nextNumber.current++))
    setDraft('')
  }

  return (
    <ChatContext.Provider
      value={{
        current,
        isAnswering: current.exchanges.at(-1)?.status === 'running',
        draft,
        setDraft,
        models,
        model,
        setModel,
        ask: (chatId) => void ask(chatId),
        stop: () => running.current?.abort(),
        startNew,
        open,
      }}
    >
      {children}
    </ChatContext.Provider>
  )
}
