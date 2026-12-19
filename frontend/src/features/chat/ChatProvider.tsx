import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ANSWER_INTERRUPTED, askQuestion } from '@/api/chat'
import { ApiError } from '@/api/client'
import type { ChatStep, ModelChoice } from '@/api/types'
import { ChatContext, type CurrentChat, type Exchange } from './chat-context.ts'
import { canBeAsked } from './question.ts'
import { AGENT_KEY, chatKey, CHATS_KEY, useAgentOffer, useChatModels } from './useChats.ts'

// The server has switched the agent or the web search off since we asked what it offers.
const OFFER_IS_OLD = ['agent_not_available', 'web_search_not_available']

function explain(error: unknown, hasText: boolean, steps: number): string {
  if (!(error instanceof ApiError)) return 'Something went wrong. Please try again later.'
  // The server writes whole sentences, but ends only some of them with a full stop.
  const message = /[.!?]$/.test(error.message) ? error.message : `${error.message}.`
  if (error.code === ANSWER_INTERRUPTED) {
    return `${message} It may have been saved and charged all the same.`
  }
  if (error.code === 'agent_budget_too_low') {
    // A run of the agent needs more of the limit than a normal answer.
    return `${message} A question without agent mode costs less and may still be possible.`
  }
  if (steps > 0) {
    // Every step was a call to the model, so it was paid, also without an answer at the end.
    return `${message} No answer was saved. The steps above still count towards your daily limit.`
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
  const offer = useAgentOffer().data
  const agentOffer = { agent: offer?.available ?? false, webSearch: offer?.web_search ?? false }
  const [wantsAgent, setWantsAgent] = useState(false) // never on by itself
  const [wantsWeb, setWantsWeb] = useState(false)
  // The agent works with the default model only. We never change the model for it: the
  // default one costs money, and the user may have chosen one that does not.
  const canUseAgent = agentOffer.agent && model === 'default'
  const agentMode = wantsAgent && canUseAgent
  const webSearch = agentMode && wantsWeb && agentOffer.webSearch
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
    const steps: ChatStep[] = []
    const change = (changes: Partial<Exchange>, chatChanges: Partial<CurrentChat> = {}) =>
      setCurrent((chat) => ({
        ...chat,
        ...chatChanges,
        exchanges: chat.exchanges.map((one) => (one.id === id ? { ...one, ...changes } : one)),
      }))

    setDraft('')
    // The yes to the web was for this question. The next one needs its own.
    setWantsWeb(false)
    setCurrent((chat) => {
      const target = chatId === null || chat.chatId === chatId ? chat : savedChat(chatId)
      const exchange: Exchange = {
        id,
        question,
        askedAt: new Date(),
        answer,
        status: 'running',
        steps: agentMode ? [] : undefined,
      }
      return { ...target, exchanges: [...target.exchanges, exchange] }
    })
    const startedAt = performance.now()
    try {
      const choice = { model, agent: agentMode, webSearch }
      const done = await askQuestion(question, chatId, choice, controller.signal, {
        onText: (text) => {
          answer += text
          change({ answer })
        },
        onStep: (step) => {
          steps.push(step)
          change({ steps: [...steps] })
        },
      })
      const result: Exchange['result'] = {
        messageId: done.message_id,
        answeredAt: new Date(),
        refused: done.refused,
        sources: done.sources,
        report: done.report ?? false,
        textRemoved: done.text_removed ?? false,
        model: done.model,
        metrics: {
          latencyMs: performance.now() - startedAt,
          costUsd: done.cost_usd,
          isEstimate: done.cost_is_estimate,
          cached: done.cached ?? false,
        },
      }
      change({ status: 'done', result }, { chatId: done.session_id })
    } catch (error) {
      if (controller.signal.aborted) change({ status: 'stopped' })
      else
        change({
          status: 'failed',
          problem: explain(error, answer !== '', steps.length),
        })
      if (error instanceof ApiError && OFFER_IS_OLD.includes(error.code)) {
        void queryClient.invalidateQueries({ queryKey: AGENT_KEY }) // ask again what it offers
      }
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
    setWantsWeb(false)
  }

  function setAgentMode(isOn: boolean): void {
    setWantsAgent(isOn)
    if (!isOn) setWantsWeb(false) // switching the agent on again must not bring the web back
  }

  function chooseModel(next: ModelChoice): void {
    setModel(next)
    // Another model switches the agent off. Going back does not switch it on again.
    if (next !== 'default') setAgentMode(false)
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
        setModel: chooseModel,
        agentOffer,
        canUseAgent,
        agentMode,
        setAgentMode,
        webSearch,
        setWebSearch: setWantsWeb,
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
