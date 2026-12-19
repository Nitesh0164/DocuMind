import type { AnySource, WebSource } from '@/api/types'
import { formatTimestamp } from '@/lib/format'

/** For example "0:30–1:00". Nothing if the source is not a passage of a video. */
export function formatTimeRange(source: AnySource): string | null {
  if (source.kind === 'summary' || source.kind === 'web') return null
  const { type, start_seconds, end_seconds } = source
  if (type !== 'video' || start_seconds === null || end_seconds === null) return null
  return `${formatTimestamp(start_seconds)}–${formatTimestamp(end_seconds)}`
}

/**
 * The address of a web source, if it is safe to open. Otherwise the source is shown
 * without a link.
 *
 * The server checks it too. But a link is the one place where text from the web can make
 * the browser do something, so the page that builds the link checks it again.
 */
export function getWebLink(source: WebSource): URL | null {
  try {
    const url = new URL(source.url)
    const isWeb = url.protocol === 'https:' || url.protocol === 'http:'
    // "https://bank.example@evil.example" opens evil.example. No honest link needs a name.
    return isWeb && url.username === '' && url.password === '' ? url : null
  } catch {
    return null // not an address at all
  }
}

/** What a source is called: its file, or the title of its web page. */
export function getSourceName(source: AnySource): string {
  if (source.kind !== 'web') return source.filename
  return source.title.trim() || getWebLink(source)?.hostname || 'Web page'
}

/** Says in a word or two what kind of source it is, and where in the file. */
export function getShortPlace(source: AnySource): string | null {
  if (source.kind === 'web') return 'Web'
  if (source.kind === 'summary') return 'Summary'
  return source.page === null ? formatTimeRange(source) : `p. ${source.page}`
}

/** The source in words. A web page gets `address` behind its title. */
function describePlace(source: AnySource, address: string | null = null): string {
  if (source.kind === 'web') {
    const name = `web page ${getSourceName(source)}`
    return address ? `${name} (${address})` : name
  }
  if (source.kind === 'summary') return `summary of ${source.filename}`
  const place = source.page === null ? formatTimeRange(source) : `page ${source.page}`
  return place === null ? source.filename : `${source.filename}, ${place}`
}

/** For the label of a button. Of a web page it names only the site: that is short. */
export function describeSource(source: AnySource): string {
  const site = source.kind === 'web' ? getWebLink(source)?.hostname : null
  return `Source ${source.number}: ${describePlace(source, site)}`
}

/** The numbers in the answer mean nothing without the list of sources. */
export function getCopyText(answer: string, sources: AnySource[]): string {
  if (sources.length === 0) return answer
  const lines = sources.map((source) => {
    const address = source.kind === 'web' ? getWebLink(source)?.href : null
    return `[${source.number}] ${describePlace(source, address)}`
  })
  return `${answer}\n\nSources:\n${lines.join('\n')}`
}
