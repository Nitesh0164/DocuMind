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
  /** 'demo': one account for many visitors. It reads and asks, and changes no document. */
  role: 'user' | 'admin' | 'demo'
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
  /** Missing in answers from before the agent. Those are all passages. */
  kind?: 'passage'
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

/** A cited summary of a whole document. Only the agent writes one. */
export interface SummarySource {
  kind: 'summary'
  number: number
  document_id: string
  filename: string
  type: UserDocument['type']
}

/** A cited page from the public web. Only the agent finds one, if the user allowed it. */
export interface WebSource {
  kind: 'web'
  number: number
  /** Somebody else's text. It becomes a link only through getWebLink() in sources.ts. */
  url: string
  title: string
}

/** `kind` says which of the three it is. */
export type AnySource = ChatSource | SummarySource | WebSource

/** A tool that the agent has used. The server writes it, and never repeats the model. */
export interface ChatStep {
  /** From 1. */
  number: number
  /** For example "search_documents", or "unknown". */
  tool: string
  /** False if the tool was refused or has failed. The answer can still follow. */
  ok: boolean
  /** One sentence about what happened. */
  note: string
  /** The numbers of the sources that this step has read. */
  sources: number[]
}

/** What the agent can do on this server. Both are off unless the server says otherwise. */
export interface AgentOffer {
  available: boolean
  web_search: boolean
  model: string | null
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
  sources: AnySource[]
  /** As text, because a JSON number can lose digits. null if it could not be read. */
  cost_usd: string | null
  cost_is_estimate: boolean
  /** The model that wrote the answer. Missing from servers before Phase 7.3. */
  model?: string | null
  /** True if the answer is a report in Markdown. Only the agent writes one. */
  report?: boolean
  /** True if the end of the answer named no source and was removed by the server. */
  text_removed?: boolean
  /**
   * True if this is the saved answer to the same question about the same documents, from
   * within the last hour. No model was asked, so it cost nothing.
   */
  cached?: boolean
}

/** A list that comes in pages. `next_cursor` leads to the next one. null on the last one. */
interface Page {
  next_cursor: string | null
}

export interface DocumentPage extends Page {
  items: UserDocument[]
  /** All documents of the user, not only those of this page. */
  total: number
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
  sources: AnySource[]
  refused: boolean
  /** The model that wrote an answer. null for questions. */
  model?: string | null
  /** The tools that the agent used. null or missing if the agent did not write this. */
  steps?: ChatStep[] | null
  /** True if `content` is a report in Markdown. */
  report?: boolean
  /** True if text without a source was removed from the end of this answer. */
  text_removed?: boolean
  /** The IDs of cited documents that were deleted since. Missing from older servers. */
  deleted_documents?: string[]
  created_at: string
}

/** A chat with some of its messages, the oldest of them first. The next page is older. */
export interface SavedChatPage extends SavedChat, Page {
  messages: SavedMessage[]
}

// --- The admin page. Numbers and account data, and nothing that a user wrote. ---

/** Costs in US dollars, as exact text like "0.00031200". */
export interface AdminCosts {
  /** Known exactly: the provider said what each of these calls used. */
  recorded_usd: string
  /** An upper limit for calls whose real cost is not known. Not part of `recorded_usd`. */
  estimated_usd: string
  /** Calls of a model, paid or free. Without answers from the cache. */
  model_calls: number
  estimated_calls: number
  /** Answers that came from the cache. Each cost nothing. */
  cache_hits: number
}

export interface AdminDailyCosts extends AdminCosts {
  /** A day in UTC, like "2026-12-19". */
  day: string
}

export interface AdminGroup {
  documents: number
  size_bytes: number
}

export interface AdminSummary {
  users: number
  documents: number
  storage_bytes: number
  by_status: (AdminGroup & { status: UserDocument['status'] })[]
  by_type: (AdminGroup & { type: UserDocument['type'] })[]
  /** Of all time. */
  costs: AdminCosts
}

export interface AdminUser {
  id: string
  email: string
  full_name: string | null
  role: User['role']
  is_active: boolean
  created_at: string
  documents: number
  storage_bytes: number
  recorded_usd: string
  estimated_usd: string
}

/** A document as an admin sees it: without its name and without its content. */
export interface AdminDocument {
  id: string
  owner_id: string
  owner_email: string
  type: UserDocument['type']
  size_bytes: number
  status: UserDocument['status']
  created_at: string
}

/** What is left to do after a document was deleted. No file name and no place of a file. */
export interface AdminCleanup {
  document_id: string
  owner_id: string
  status: 'pending' | 'confirming' | 'failed'
  /** Tries since the last progress. */
  attempts: number
  /** A short code, for example "vectors_unavailable". */
  last_error: string | null
  created_at: string
  updated_at: string
  next_attempt_at: string
}

export interface AdminCleanups {
  /** `verified`: removed, and found empty at a later look. Those are only counted. */
  counts: { pending: number; confirming: number; verified: number; failed: number }
  /** Those that are not verified. The failed ones first, then the oldest. */
  items: AdminCleanup[]
}

export interface AdminUserPage extends Page {
  items: AdminUser[]
  total: number
}

export interface AdminDocumentPage extends Page {
  items: AdminDocument[]
  total: number
}
