import { MIN_PASSWORD_LENGTH } from './validation.ts'

export interface PasswordStrength {
  /** How many of the four bars are filled. */
  bars: 0 | 1 | 2 | 3 | 4
  label: string
}

const COMMON_WORDS = [
  'password',
  'passwort',
  'documind',
  'iloveyou',
  'welcome',
  'letmein',
  'qwertz',
  'qwerty',
  '123456',
  'abc123',
  'admin',
]

/** What an attacker tries first: common words, and the user's own name and email. */
function getGuessableWords(personal: string[]): string[] {
  const own = personal.flatMap((text) => text.toLowerCase().split(/[^\p{L}\p{N}]+/u))
  return [...COMMON_WORDS, ...own.filter((word) => [...word].length >= 3)]
}

/**
 * Estimates how hard a password is to guess. This is advice only and never blocks the form.
 *
 * It cannot know whether a password was stolen somewhere else.
 */
export function rateNewPassword(password: string, personal: string[]): PasswordStrength {
  const length = [...password].length
  if (length === 0) return { bars: 0, label: '' }
  if (length < MIN_PASSWORD_LENGTH) return { bars: 1, label: 'Too short' }

  // "password1234" has 12 characters, but only "1234" is hard to guess.
  let rest = password.toLowerCase()
  for (const word of getGuessableWords(personal)) rest = rest.replaceAll(word, '')
  if ([...rest].length < 8 || new Set(rest).size < 5) return { bars: 1, label: 'Easy to guess' }

  const kinds = [/\p{Ll}/u, /\p{Lu}/u, /\p{N}/u, /[^\p{L}\p{N}]/u]
  const isLong = length >= 16
  // Other characters cannot make up for a very short password.
  const isMixed = length >= 12 && kinds.filter((kind) => kind.test(password)).length >= 3
  if (isLong && isMixed) return { bars: 4, label: 'Strong' }
  if (isLong || isMixed) return { bars: 3, label: 'Good' }
  return { bars: 2, label: 'Fair' }
}
