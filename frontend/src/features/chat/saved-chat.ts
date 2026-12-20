import type { SavedChatPage } from '@/api/types'
import type { Exchange } from './chat-context.ts'

/** Turns saved messages into questions with their answers, the oldest first. */
export function toExchanges(pages: SavedChatPage[]): Exchange[] {
  const exchanges: Exchange[] = []
  let question: SavedChatPage['messages'][number] | null = null

  // The first page has the newest messages. Inside of a page, the oldest is first.
  for (const message of pages.toReversed().flatMap(({ messages }) => messages)) {
    if (message.role === 'user') {
      question = message
    } else if (question) {
      exchanges.push({
        id: message.id,
        question: question.content,
        askedAt: new Date(question.created_at),
        answer: message.content,
        status: 'done',
        steps: message.steps ?? undefined, // null: the agent did not write this answer
        result: {
          messageId: message.id,
          answeredAt: new Date(message.created_at),
          refused: message.refused,
          sources: message.sources,
          deletedDocuments: message.deleted_documents,
          report: message.report ?? false,
          textRemoved: message.text_removed ?? false,
          model: message.model,
        },
      })
      question = null
    }
  }
  return exchanges
}

/**
 * Adds the exchanges of this visit to the saved ones.
 *
 * An answer can be in both, if the saved chat was loaded again. Then the one of this visit
 * stays, because only it knows its cost and how long it took.
 */
export function mergeExchanges(saved: Exchange[], current: Exchange[]): Exchange[] {
  const known = new Set(current.map(({ result }) => result?.messageId))
  return [...saved.filter(({ result }) => !known.has(result?.messageId)), ...current]
}
