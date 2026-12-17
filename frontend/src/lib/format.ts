/** For example "820 KB" or "1.4 MB". */
export function formatFileSize(bytes: number): string {
  const [value, unit] = bytes < 1024 * 1024 ? [bytes / 1024, 'KB'] : [bytes / 1024 ** 2, 'MB']
  const digits = unit === 'MB' && value < 10 ? 1 : 0
  return `${Math.max(value, 1).toFixed(digits)} ${unit}`
}

/** The date and time in the language and time zone of the user. */
export function formatDateTime(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(iso),
  )
}

/** Only the time if it was today, and otherwise the date as well. */
export function formatMoment(date: Date): string {
  const isToday = date.toDateString() === new Date().toDateString()
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: isToday ? undefined : 'medium',
    timeStyle: 'short',
  }).format(date)
}

/** Cuts a long text after a whole word, if there is one. */
export function shorten(text: string, maxLength: number): string {
  const characters = [...text] // an emoji is one character here, and not two
  if (characters.length <= maxLength) return text
  return `${characters
    .slice(0, maxLength)
    .join('')
    .replace(/\s+\S*$/, '')}…`
}

/** For example "1.7 s". */
export function formatSeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`
}

/** A moment in a video, for example "1:05". */
export function formatTimestamp(seconds: number): string {
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

/** An answer costs far less than a cent, so two decimals would always say "$0.00". */
export function formatCost(dollars: string): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 0,
    maximumSignificantDigits: 2,
  }).format(Number(dollars))
}
