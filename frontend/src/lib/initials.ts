const characters = new Intl.Segmenter(undefined, { granularity: 'grapheme' })

/** The first character as people see it. For JavaScript, "नि" or "é" can be several. */
function firstCharacter(word: string): string {
  return [...characters.segment(word)][0]?.segment ?? ''
}

/** "Anna Maria Muster" gives "AM": the first and the last word. One word gives one letter. */
export function getInitials(name: string): string {
  const words = name.trim().split(/\s+/)
  const chosen = words.length > 1 ? [words[0], words[words.length - 1]] : words
  return chosen
    .map((word) => firstCharacter(word ?? ''))
    .join('')
    .toUpperCase()
}
