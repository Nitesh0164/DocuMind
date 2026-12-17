import { expect, it } from 'vitest'
import { rateNewPassword } from './password-strength.ts'

it.each([
  ['', 0, ''],
  ['Ab1!Cd2?', 1, 'Too short'], // 8 characters of all kinds are still too few
  ['Ab1!Cd2?E', 2, 'Fair'], // 9 are allowed, but not "Good"
  ['password1234', 1, 'Easy to guess'],
  ['aaaaaaaaaaaaaaaaaaaa', 1, 'Easy to guess'],
  ['AnnaMuster2026!', 1, 'Easy to guess'], // the name and the year
  ['tigerlampsky', 2, 'Fair'],
  ['correct horse battery', 3, 'Good'], // long
  ['Tiger7lamp!y', 3, 'Good'], // mixed
  ['Tiger7lamp!y and a boat', 4, 'Strong'],
])('%s gets %i bars', (password, bars, label) => {
  const rating = rateNewPassword(password, ['Anna Muster', 'anna@example.com'])
  expect(rating).toEqual({ bars, label })
})
