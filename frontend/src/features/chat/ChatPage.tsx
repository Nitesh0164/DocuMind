import { useEffect } from 'react'
import { Navigate, useParams } from 'react-router'
import { useChat } from './chat-context.ts'
import { Conversation } from './Conversation.tsx'

/** "/" is the current chat, and "/chats/<ID>" a saved one. Only the second survives a reload. */
export function ChatPage() {
  const { chatId: idInAddress } = useParams()
  const { current, open } = useChat()
  const chatId = idInAddress ?? current.chatId
  const isCurrent = chatId === current.chatId

  // Not while an answer is written in another chat: the user must be able to go back to it.
  useEffect(() => {
    if (idInAddress) open(idInAddress)
  }, [idInAddress, open])

  return (
    <>
      {/* A new chat gets its address with its first answer. */}
      {!idInAddress && chatId && <Navigate to={`/chats/${chatId}`} replace />}
      <Conversation key={isCurrent ? current.key : chatId} chatId={chatId} isCurrent={isCurrent} />
    </>
  )
}
