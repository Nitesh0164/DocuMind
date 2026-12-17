import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { logOut } from '@/api/session'

// Remove everything that a test leaves behind, so tests cannot affect each other.
afterEach(() => {
  cleanup()
  logOut()
  vi.unstubAllGlobals()
})
