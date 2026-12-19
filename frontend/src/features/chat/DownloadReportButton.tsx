import { DownloadIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { downloadReport } from './report.ts'

interface DownloadReportButtonProps {
  /** The Markdown as the server wrote it. */
  report: string
  writtenAt: Date
}

export function DownloadReportButton({ report, writtenAt }: DownloadReportButtonProps) {
  return (
    <Button
      variant="outline"
      size="small"
      onClick={() => downloadReport(report, writtenAt)}
      className="gap-2"
    >
      <DownloadIcon width={16} height={16} />
      Download report (.md)
    </Button>
  )
}
