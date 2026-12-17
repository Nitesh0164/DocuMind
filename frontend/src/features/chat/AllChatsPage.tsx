import { Link } from 'react-router'
import { ClockIcon } from '@/components/icons'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { PageCard, PageTitle } from '@/layout/PageCard'
import { formatDateTime, shorten } from '@/lib/format'
import { usePageTitle } from '@/lib/usePageTitle'
import { useChats } from './useChats.ts'

/** The server cuts titles at 200, often inside of a word. One less removes that word. */
const MAX_TITLE_LENGTH = 199

function Chats() {
  const query = useChats()
  const { data, error, isFetching, isFetchingNextPage, isFetchNextPageError } = query

  if (!data) {
    if (!error) {
      return (
        <p role="status" className="text-muted-foreground">
          Loading your chats…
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

  const chats = data.pages.flatMap(({ items }) => items)
  if (chats.length === 0) {
    return (
      <div className="py-6 text-center">
        <h2 className="font-semibold">You have no chats yet</h2>
        <p className="text-muted-foreground mt-1 text-sm">
          Every question that gets an answer is saved here.
        </p>
      </div>
    )
  }

  return (
    <>
      {error && !isFetchNextPageError && (
        <Alert kind="error">This list may be out of date. {error.message}</Alert>
      )}
      <ul aria-label="Your chats" className="flex flex-col gap-2">
        {chats.map(({ id, title, updated_at }) => (
          <li key={id}>
            <Link
              to={`/chats/${id}`}
              title={title}
              className="hover:bg-secondary block rounded-2xl border px-4 py-3.5"
            >
              <span dir="auto" className="line-clamp-2 text-[15px] font-medium break-words">
                {shorten(title, MAX_TITLE_LENGTH)}
              </span>
              <span className="text-muted-foreground mt-0.5 block text-[13px]">
                Last answer: {formatDateTime(updated_at)}
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {isFetchNextPageError && <Alert kind="error">More chats could not be loaded.</Alert>}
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
          {isFetchingNextPage ? 'Loading…' : 'Show more chats'}
        </Button>
      )}
    </>
  )
}

export function AllChatsPage() {
  usePageTitle('Chat History')
  return (
    <PageCard className="overflow-y-auto pb-6">
      <PageTitle icon={<ClockIcon width={26} height={26} />}>Chat History</PageTitle>
      <div className="mt-[22px] flex flex-col gap-3">
        <Chats />
      </div>
    </PageCard>
  )
}
