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
