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

export function formatTime(date: Date): string {
  return new Intl.DateTimeFormat(undefined, { timeStyle: 'short' }).format(date)
}

/** For example "1.7 s". */
export function formatSeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`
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
