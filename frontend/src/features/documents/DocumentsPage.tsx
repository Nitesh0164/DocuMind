import { LayersIcon } from '@/components/icons'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { PageCard, PageTitle } from '@/layout/PageCard'
import { usePageTitle } from '@/lib/usePageTitle'
import { DocumentList } from './DocumentList.tsx'
import { UploadArea } from './UploadArea.tsx'
import { MAX_LISTED, useDocuments } from './useDocuments.ts'

function Documents() {
  const { data: documents, error, isFetching, refetch } = useDocuments()

  if (!documents) {
    if (!error) {
      return (
        <p role="status" className="text-muted-foreground">
          Loading your documents…
        </p>
      )
    }
    return (
      <div className="flex flex-col items-start gap-3">
        <Alert kind="error">{error.message}</Alert>
        <Button
          variant="outline"
          size="medium"
          aria-disabled={isFetching}
          onClick={() => void refetch()}
        >
          Try again
        </Button>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-3">
      {error && <Alert kind="error">This list may be out of date. {error.message}</Alert>}
      {documents.length > 0 ? (
        <DocumentList documents={documents} />
      ) : (
        <div className="py-6 text-center">
          <h2 className="font-semibold">You have no documents yet</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Upload your first file. Its status changes to “Ready” when it has been read.
          </p>
        </div>
      )}
      {documents.length >= MAX_LISTED && (
        <p className="text-muted-foreground text-sm">Only your newest {MAX_LISTED} are shown.</p>
      )}
    </div>
  )
}

export function DocumentsPage() {
  usePageTitle('Documents')
  return (
    <PageCard className="overflow-y-auto pb-6">
      <PageTitle icon={<LayersIcon width={26} height={26} />}>Documents</PageTitle>
      <div className="mt-[22px] flex flex-col gap-6">
        <UploadArea />
        <Documents />
      </div>
    </PageCard>
  )
}
