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

/**
 * A sum of money with every digit that we recorded, for example "$0.100312". The admin page
 * adds many small costs, so two digits would hide most of them.
 */
export function formatAmount(dollars: string): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 8,
  }).format(Number(dollars))
}

/** What many files take together, for example "0 KB", "820 KB", "1.4 MB" or "2.3 GB". */
export function formatStorage(bytes: number): string {
  if (bytes === 0) return '0 KB'
  if (bytes < 1024 ** 3) return formatFileSize(bytes)
  const value = bytes / 1024 ** 3
  return `${value.toFixed(value < 10 ? 1 : 0)} GB`
}

/** A day in UTC like "2026-12-19", shown for example as "Dec 19". */
export function formatDay(day: string): string {
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(new Date(`${day}T00:00:00Z`))
}

/** For example "1 call" and "3 calls". */
export function formatCount(amount: number, one: string, many: string): string {
  return `${amount} ${amount === 1 ? one : many}`
}
