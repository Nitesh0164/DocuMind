import { ApiError } from '@/api/client'

// The server has the last word. These checks only give a faster and friendlier answer.
export const MIN_PASSWORD_LENGTH = 9
const MAX_PASSWORD_LENGTH = 128
const MAX_NAME_LENGTH = 100

export type FieldName = 'fullName' | 'email' | 'password' | 'confirmation'
export type FieldErrors = Partial<Record<FieldName, string>>

export function hasErrors(errors: FieldErrors): boolean {
  return Object.values(errors).some(Boolean)
}

const INVALID_EMAIL = 'Enter a valid email address, such as name@example.com.'

/** Counts an emoji as one character, like the server. */
function countCharacters(text: string): number {
  return [...text].length
}

export function checkName(name: string): string | undefined {
  if (!/\p{L}/u.test(name)) return 'Enter your full name.'
  if (countCharacters(name) > MAX_NAME_LENGTH) return `Use at most ${MAX_NAME_LENGTH} characters.`
  return undefined
}

export function checkEmail(email: string): string | undefined {
  if (!email) return 'Enter your email address.'
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? undefined : INVALID_EMAIL
}

export function checkNewPassword(password: string): string | undefined {
  const length = countCharacters(password)
  if (length < MIN_PASSWORD_LENGTH) return `Use at least ${MIN_PASSWORD_LENGTH} characters.`
  if (length > MAX_PASSWORD_LENGTH) return `Use at most ${MAX_PASSWORD_LENGTH} characters.`
  return undefined
}

/** Catches typing errors. It happens only here: the second password is never sent. */
export function checkConfirmation(password: string, confirmation: string): string | undefined {
  if (!confirmation) return 'Enter your password again.'
  return password === confirmation ? undefined : 'The passwords do not match.'
}

/** Finds the field that the server complains about. Empty if it is about no single field. */
export function getFieldErrors(error: unknown): FieldErrors {
  if (!(error instanceof ApiError)) return {}
  if (error.code === 'email_taken') return { email: `${error.message}.` }
  if (error.code !== 'validation_error') return {}
  // For example "body.email: value is not a valid email address; body.password: ..."
  const errors: FieldErrors = {}
  if (error.message.includes('body.full_name:')) errors.fullName = 'This name cannot be used.'
  if (error.message.includes('body.email:')) errors.email = INVALID_EMAIL
  if (error.message.includes('body.password:')) errors.password = 'This password cannot be used.'
  return errors
}
