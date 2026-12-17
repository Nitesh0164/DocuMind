import { createContext, useContext } from 'react'
import type { ChatSource } from '@/api/types'

/** One question and its answer. */
export interface Exchange {
  id: number
  question: string
  askedAt: Date
  /** Grows while the answer is written. */
  answer: string
  status: 'running' | 'done' | 'stopped' | 'failed'
  /** Says what went wrong, if the status is "failed". */
  problem?: string
  /** Only for complete answers. */
  result?: {
    answeredAt: Date
    latencyMs: number
    refused: boolean
    sources: ChatSource[]
    costUsd: string | null
    isEstimate: boolean
  }
}

export interface Chat {
  exchanges: Exchange[]
  /** Changes with every "New Chat". */
  conversation: number
  isAnswering: boolean
  draft: string
  setDraft: (draft: string) => void
  /** Sends the draft. Does nothing while another answer is written. */
  ask: () => void
  stop: () => void
  startNew: () => void
}

export const ChatContext = createContext<Chat | null>(null)

export function useChat(): Chat {
  const chat = useContext(ChatContext)
  if (!chat) throw new Error('useChat() needs a <ChatProvider> around it')
  return chat
}
