import type { ChatSource } from '@/api/types'
import { formatTimestamp } from '@/lib/format'

/** For example "0:30–1:00". Nothing if the source is not a video. */
export function formatTimeRange({ type, start_seconds, end_seconds }: ChatSource): string | null {
  if (type !== 'video' || start_seconds === null || end_seconds === null) return null
  return `${formatTimestamp(start_seconds)}–${formatTimestamp(end_seconds)}`
}

/** The file, and where in it. */
function describePlace(source: ChatSource): string {
  const place = source.page === null ? formatTimeRange(source) : `page ${source.page}`
  return place === null ? source.filename : `${source.filename}, ${place}`
}

export function describeSource(source: ChatSource): string {
  return `Source ${source.number}: ${describePlace(source)}`
}

/** The numbers in the answer mean nothing without the list of sources. */
export function getCopyText(answer: string, sources: ChatSource[]): string {
  if (sources.length === 0) return answer
  const lines = sources.map((source) => `[${source.number}] ${describePlace(source)}`)
  return `${answer}\n\nSources:\n${lines.join('\n')}`
}
