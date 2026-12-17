import { ApiError } from '@/api/client'
import type { Credentials } from '@/api/auth'

// The server has the last word. These checks only give a faster and friendlier answer.
export const MIN_PASSWORD_LENGTH = 12
const MAX_PASSWORD_LENGTH = 128

export type FieldErrors = Partial<Record<keyof Credentials, string>>

export function hasErrors(errors: FieldErrors): boolean {
  return Object.values(errors).some(Boolean)
}

const INVALID_EMAIL = 'Enter a valid email address, such as name@example.com.'

export function checkEmail(email: string): string | undefined {
  if (!email) return 'Enter your email address.'
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? undefined : INVALID_EMAIL
}

export function checkNewPassword(password: string): string | undefined {
  const length = [...password].length // counts an emoji as one character, like the server
  if (length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  if (length > MAX_PASSWORD_LENGTH) return `Use at most ${MAX_PASSWORD_LENGTH} characters.`
  return undefined
}

/** Finds the field that the server complains about. Empty if it is about no single field. */
export function getFieldErrors(error: unknown): FieldErrors {
  if (!(error instanceof ApiError)) return {}
  if (error.code === 'email_taken') return { email: `${error.message}.` }
  if (error.code !== 'validation_error') return {}
  // For example "body.email: value is not a valid email address; body.password: ..."
  const errors: FieldErrors = {}
  if (error.message.includes('body.email:')) errors.email = INVALID_EMAIL
  if (error.message.includes('body.password:')) errors.password = 'This password cannot be used.'
  return errors
}
