import { useInfiniteQuery } from '@tanstack/react-query'
import { getChat, listChats } from '@/api/chat'

export const CHATS_KEY = ['chats']
export const chatKey = (chatId: string | null) => ['chat', chatId]

// A cursor is the place where the next page starts. The server gives it to us with each page.
const CURSORS = {
  initialPageParam: null as string | null,
  getNextPageParam: (last: { next_cursor: string | null }) => last.next_cursor,
}

/** The saved chats, the last used first. The sidebar and the page with all chats share them. */
export function useChats() {
  return useInfiniteQuery({
    queryKey: CHATS_KEY,
    queryFn: ({ pageParam, signal }) => listChats(pageParam, signal),
    staleTime: 30_000, // a new answer makes it out of date at once: see ChatProvider
    ...CURSORS,
  })
}

/** One saved chat. Its first page has the newest messages, the next one those before them. */
export function useSavedChat(chatId: string | null, isNeeded: boolean) {
  return useInfiniteQuery({
    queryKey: chatKey(chatId),
    queryFn: ({ pageParam, signal }) => getChat(chatId ?? '', pageParam, signal),
    enabled: chatId !== null && isNeeded,
    staleTime: 30_000,
    ...CURSORS,
  })
}
