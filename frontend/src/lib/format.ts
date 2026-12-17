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
