import { createContext, useContext } from 'react'
import type { ChatSource } from '@/api/types'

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
  /** Only for complete answers. */
  result?: {
    messageId: string
    answeredAt: Date
    refused: boolean
    sources: ChatSource[]
    /** Missing for saved answers, because the server does not tell us. */
    metrics?: { latencyMs: number; costUsd: string | null; isEstimate: boolean }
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
