import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { logOut } from '@/api/session'
import { resetGoogleSignIn } from '@/features/auth/google/sign-in'

// jsdom draws nothing, so it knows no screen sizes and cannot scroll.
window.matchMedia = () => Object.assign(new EventTarget(), { matches: false }) as MediaQueryList
Element.prototype.scrollIntoView = () => {}
window.IntersectionObserver = class {
  observe() {}
  disconnect() {}
} as unknown as typeof IntersectionObserver

// Remove everything that a test leaves behind, so tests cannot affect each other.
afterEach(() => {
  cleanup()
  logOut()
  resetGoogleSignIn()
  vi.unstubAllGlobals()
})
