export const MAX_QUESTION_LENGTH = 2000

/** How many characters are too many. Counts an emoji as one, like the server. */
export function countExcess(question: string): number {
  return Math.max([...question.trim()].length - MAX_QUESTION_LENGTH, 0)
}

export function canBeAsked(question: string): boolean {
  return question.trim() !== '' && countExcess(question) === 0
}
