/** For example "documind-report-2026-12-19.md". The day is the one of the user's clock. */
export function getReportFilename(writtenAt: Date): string {
  const two = (value: number) => String(value).padStart(2, '0')
  const day = [writtenAt.getFullYear(), two(writtenAt.getMonth() + 1), two(writtenAt.getDate())]
  return `documind-report-${day.join('-')}.md`
}

/**
 * Saves a report as a Markdown file. The browser builds the file from the text that is on
 * the page already, so the server is not asked, and nothing leaves this computer.
 *
 * The name of the file comes from the date only. Nothing that a model or a document wrote
 * can become part of it.
 */
export function downloadReport(report: string, writtenAt: Date): void {
  // "text/markdown": the file is text. No program will open it as a web page.
  const file = new Blob([report], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = getReportFilename(writtenAt)
  link.click()
  URL.revokeObjectURL(url) // otherwise the file stays in the memory
}
