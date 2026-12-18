// The shapes of the API. They must match backend/src/app/schemas.

export interface ErrorBody {
  code: string
  message: string
  request_id: string
}

export interface User {
  id: string
  email: string
  /** null for accounts from before we asked for it */
  full_name: string | null
  role: 'user' | 'admin'
  created_at: string
}

export interface AccessToken {
  access_token: string
  token_type: 'bearer'
  expires_in: number
}

export interface TokenPair extends AccessToken {
  refresh_token: string
}

/** Called "document" in the API. That name already belongs to the page in a browser. */
export interface UserDocument {
  id: string
  filename: string
  type: 'pdf' | 'image' | 'video'
  size_bytes: number
  status: 'queued' | 'processing' | 'ready' | 'failed'
  /** Says why, if the status is "failed". */
  error_message: string | null
  created_at: string
  updated_at: string
}

/** Where a cited passage comes from. `number` is 1 for "[1]" in the answer. */
export interface ChatSource {
  number: number
  document_id: string
  chunk_id: string
  filename: string
  type: UserDocument['type']
  /** Only PDFs have pages. */
  page: number | null
  /** Only videos have a time. It is in seconds from the start of the video. */
  start_seconds: number | null
  end_seconds: number | null
}

/** What the user can choose for an answer. "local" runs on the server's own machine. */
export type ModelChoice = 'default' | 'local'

export interface ChatModel {
  id: ModelChoice
  /** The name of the model, for example "gpt-6-luna". */
  name: string
  /** True if it runs on the server's own machine and costs nothing. */
  local: boolean
  /** True if it has not passed the quality check. The server offers it to developers only. */
  experimental?: boolean
}

/** The default is the first one. */
export interface ChatModelList {
  items: ChatModel[]
}

/** The end of an answer, which is now complete and saved. */
export interface ChatDone {
  session_id: string
  message_id: string
  /** True if the documents do not contain the answer. */
  refused: boolean
  sources: ChatSource[]
  /** As text, because a JSON number can lose digits. null if it could not be read. */
  cost_usd: string | null
  cost_is_estimate: boolean
  /** The model that wrote the answer. Missing from servers before Phase 7.3. */
  model?: string | null
}

/** A list that comes in pages. `next_cursor` leads to the next one. null on the last one. */
interface Page {
  next_cursor: string | null
}

export interface SavedChat {
  id: string
  /** The start of the first question. */
  title: string
  created_at: string
  /** When the last question was answered. */
  updated_at: string
}

export interface SavedChatList extends Page {
  items: SavedChat[]
}

export interface SavedMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources: ChatSource[]
  refused: boolean
  /** The model that wrote an answer. null for questions. */
  model?: string | null
  created_at: string
}

/** A chat with some of its messages, the oldest of them first. The next page is older. */
export interface SavedChatPage extends SavedChat, Page {
  messages: SavedMessage[]
}
