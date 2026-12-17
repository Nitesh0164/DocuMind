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
