import { LayersIcon } from '@/components/icons'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { useIsDemo } from '@/features/auth/auth-context'
import { PageCard, PageTitle } from '@/layout/PageCard'
import { usePageTitle } from '@/lib/usePageTitle'
import { DocumentList } from './DocumentList.tsx'
import { UploadArea } from './UploadArea.tsx'
import { useDocuments } from './useDocuments.ts'

function Documents() {
  const { documents, query } = useDocuments()
  const { error, isFetching, isFetchingNextPage, isFetchNextPageError } = query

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
          onClick={() => void query.refetch()}
        >
          Try again
        </Button>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-3">
      {error && !isFetchNextPageError && (
        <Alert kind="error">This list may be out of date. {error.message}</Alert>
      )}
      <DocumentList documents={documents} />
      {isFetchNextPageError && <Alert kind="error">More documents could not be loaded.</Alert>}
      {query.hasNextPage && (
        <Button
          variant="outline"
          size="medium"
          aria-disabled={isFetchingNextPage}
          onClick={() => {
            if (!isFetchingNextPage) void query.fetchNextPage()
          }}
          className="self-center"
        >
          {isFetchingNextPage ? 'Loading…' : 'Load more'}
        </Button>
      )}
    </div>
  )
}

export function DocumentsPage() {
  usePageTitle('Documents')
  const isDemo = useIsDemo()
  return (
    <PageCard className="overflow-y-auto pb-6">
      <PageTitle icon={<LayersIcon width={26} height={26} />}>Documents</PageTitle>
      <div className="mt-[22px] flex flex-col gap-6">
        {isDemo ? (
          <Alert kind="info">
            This is a demo account. You can open these documents and ask questions about
            them. Uploading and deleting are switched off.
          </Alert>
        ) : (
          <UploadArea />
        )}
        <Documents />
      </div>
    </PageCard>
  )
}
