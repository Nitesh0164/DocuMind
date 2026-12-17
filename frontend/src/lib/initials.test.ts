import { expect, it } from 'vitest'
import { getInitials } from './initials.ts'

it.each([
  ['Nitesh Sharma', 'NS'],
  ['anna maria muster', 'AM'],
  ['Cher', 'C'],
  ['anna@example.com', 'A'], // the email of an account without a name
  ['  Élodie   Öz ', 'ÉÖ'],
  ['नितेश शर्मा', 'निश'], // "नि" is one character for people, and two for JavaScript
  ['王小明', '王'],
])('%s gives %s', (name, initials) => {
  expect(getInitials(name)).toBe(initials)
})
