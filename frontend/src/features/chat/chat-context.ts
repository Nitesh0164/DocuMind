import { createContext, useContext } from 'react'
import type { AnySource, ChatModel, ChatStep, ModelChoice } from '@/api/types'

/** One question and its answer. */
export interface Exchange {
  id: string
  question: string
  askedAt: Date
  /** Grows while the answer is written. */
  answer: string
  status: 'running' | 'done' | 'stopped' | 'failed'
  /** Says what went wrong, if the status is "failed". */
  problem?: string
  /**
   * The tools that the agent used, in their order. Grows while the agent works. Missing if
   * the agent was not asked. Empty if it was asked and used no tool.
   */
  steps?: ChatStep[]
  /** Only for complete answers. */
  result?: {
    messageId: string
    answeredAt: Date
    refused: boolean
    sources: AnySource[]
    /** The IDs of cited documents that were deleted since. Only saved answers know this. */
    deletedDocuments?: string[]
    /** True if the answer is a report in Markdown, which can be saved as a file. */
    report?: boolean
    /** True if the server removed text without a source. The answer may be incomplete. */
    textRemoved?: boolean
    /** The model that wrote it, if the server says so. */
    model?: string | null
    /** Missing for saved answers, because the server does not tell us. */
    metrics?: {
      latencyMs: number
      costUsd: string | null
      isEstimate: boolean
      /** True if the server gave a saved answer again and asked no model. */
      cached?: boolean
    }
  }
}

/** The chat that the user works with. It stays when the page changes. */
export interface CurrentChat {
  /** Stays the same when a new chat gets its ID, so that the page is not built again. */
  key: string
  /** null until the first answer is saved. */
  chatId: string | null
  /** True if it was started here. Then `exchanges` has all of it. */
  isNew: boolean
  /** Those of this visit. The earlier ones come from the server. */
  exchanges: Exchange[]
}

export interface Chat {
  current: CurrentChat
  isAnswering: boolean
  draft: string
  setDraft: (draft: string) => void
  /** What the server offers, the default first. One or none means: there is no choice. */
  models: ChatModel[]
  /** Who answers the next question. Always one of `models`, or the default. */
  model: ModelChoice
  setModel: (model: ModelChoice) => void
  /** What the server offers. Both are false until it says otherwise. */
  agentOffer: { agent: boolean; webSearch: boolean }
  /** False if another model than the default is chosen: the agent works only with that one. */
  canUseAgent: boolean
  /** True if the agent answers the next question. Only the user switches it on. */
  agentMode: boolean
  setAgentMode: (isOn: boolean) => void
  /** The user's yes to one web search. It is for the next question only. */
  webSearch: boolean
  setWebSearch: (isAllowed: boolean) => void
  /** Sends the draft to a chat. Does nothing while another answer is written. */
  ask: (chatId: string | null) => void
  stop: () => void
  startNew: () => void
  /** Makes a saved chat the current one, unless an answer is being written in another. */
  open: (chatId: string) => void
}

export const ChatContext = createContext<Chat | null>(null)

export function useChat(): Chat {
  const chat = useContext(ChatContext)
  if (!chat) throw new Error('useChat() needs a <ChatProvider> around it')
  return chat
}
