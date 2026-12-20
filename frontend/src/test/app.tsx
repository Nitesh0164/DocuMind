import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { StrictMode } from 'react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import { MemoryRouter } from 'react-router'
import type { AgentOffer, ChatModel } from '@/api/types'
import App from '@/App'
import { AuthProvider } from '@/features/auth/AuthProvider'
import { createQueryClient } from '@/lib/queryClient'
import { json, type FakeRequest } from './fakeApi.ts'

export function tokensFor(name: string) {
  return {
    access_token: name,
    refresh_token: `${name}-refresh`,
    token_type: 'bearer' as const,
    expires_in: 900,
  }
}

export function userNamed(name: string) {
  return {
    id: '1',
    email: `${name}@example.com`,
    full_name: `${name} Muster`,
    role: 'user',
    created_at: '',
  }
}

export const DEFAULT_MODEL: ChatModel = { id: 'default', name: 'gpt-6-luna', local: false }
export const LOCAL_MODEL: ChatModel = { id: 'local', name: 'documind-qwen', local: true }
/** As the server offers it to an admin while LOCAL_MODEL_EXPERIMENTAL is on. */
export const EXPERIMENTAL_MODEL: ChatModel = { ...LOCAL_MODEL, experimental: true }

/** As a server answers on which nobody has switched the agent on. */
export const NO_AGENT: AgentOffer = { available: false, web_search: false, model: null }
export const AGENT_WITH_WEB: AgentOffer = { available: true, web_search: true, model: 'gpt-6-luna' }

/** A backend in which everything works. The access token is the name of the user. */
export function workingBackend({ path, token, body }: FakeRequest): Response {
  if (path === '/auth/me') return json(200, userNamed(token ?? ''))
  if (path.startsWith('/documents?')) return json(200, { items: [], next_cursor: null, total: 0 })
  if (path === '/chat/models') return json(200, { items: [DEFAULT_MODEL] })
  if (path === '/chat/agent') return json(200, NO_AGENT)
  if (path.startsWith('/chat/sessions?')) return json(200, { items: [], next_cursor: null })
  const { email } = body as { email: string }
  if (path === '/auth/register') return json(201, userNamed(email.replace('@example.com', '')))
  return json(200, tokensFor(email.replace('@example.com', '')))
}

interface OpenAppOptions {
  /** Like the real app in development: React shows every component twice, to find code
   * that cannot cope with being removed and shown again. */
  strict?: boolean
}

export function openApp(path = '/', { strict = false }: OpenAppOptions = {}): UserEvent {
  const app = (
    <QueryClientProvider client={createQueryClient()}>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          <App />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>
  )
  render(strict ? <StrictMode>{app}</StrictMode> : app)
  // The file picker of the app accepts only some types. Dropped files do not care, so test both.
  return userEvent.setup({ applyAccept: false })
}
