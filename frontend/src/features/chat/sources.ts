import type { ChatSource } from '@/api/types'

export function describeSource({ number, filename, page }: ChatSource): string {
  return `Source ${number}: ${filename}${page === null ? '' : `, page ${page}`}`
}

/** The numbers in the answer mean nothing without the list of sources. */
export function getCopyText(answer: string, sources: ChatSource[]): string {
  if (sources.length === 0) return answer
  const lines = sources.map(
    ({ number, filename, page }) =>
      `[${number}] ${filename}${page === null ? '' : `, page ${page}`}`,
  )
  return `${answer}\n\nSources:\n${lines.join('\n')}`
}
