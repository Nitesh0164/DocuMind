import type { ReactNode } from 'react'
import type {
  AdminCleanup,
  AdminCleanups,
  AdminDocument,
  AdminSummary,
  AdminUser,
} from '@/api/types'
import { ChartIcon } from '@/components/icons'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { DocumentStatusLabel } from '@/features/documents/DocumentStatusLabel'
import { PageCard, PageTitle } from '@/layout/PageCard'
import {
  formatAmount,
  formatCount,
  formatDateTime,
  formatFileSize,
  formatStorage,
} from '@/lib/format'
import { usePageTitle } from '@/lib/usePageTitle'
import { cn } from '@/lib/utils'
import { DailyCosts } from './DailyCosts.tsx'
import {
  useAdminCleanups,
  useAdminDailyCosts,
  useAdminDocuments,
  useAdminSummary,
  useAdminUsers,
} from './useAdmin.ts'

const ROLE_NAMES = { admin: 'Admin', user: 'User', demo: 'Demo' } // one for each role
const CELL = 'px-4 py-2.5'
const NUMBER = cn(CELL, 'text-right tabular-nums whitespace-nowrap')
const HEAD_ROW = 'text-muted-foreground border-b text-[13px] [&>th]:font-medium'
const ROW = 'border-b last:border-b-0'
const TYPE_NAMES: Record<AdminDocument['type'], string> = {
  pdf: 'PDF',
  image: 'Image',
  video: 'Video',
}

interface LoadedProps<T> {
  query: {
    data: T | undefined
    error: Error | null
    isFetching: boolean
    refetch: () => unknown
  }
  /** What to say while the first answer is on its way. */
  loading: string
  /** True if only a further page failed. Then the list says so itself, at its end. */
  onlyMoreFailed?: boolean
  children: (data: T) => ReactNode
}

/** Waits for a question to the server, and offers to ask again if it fails. */
function Loaded<T>({ query, loading, onlyMoreFailed = false, children }: LoadedProps<T>) {
  const { data, error, isFetching } = query
  if (data === undefined) {
    if (!error) {
      return (
        <p role="status" className="text-muted-foreground">
          {loading}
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
    <>
      {error && !onlyMoreFailed && (
        <Alert kind="error">These numbers may be out of date. {error.message}</Alert>
      )}
      {children(data)}
    </>
  )
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <div>
        <h2 className="text-lg font-semibold">{title}</h2>
        {note && <p className="text-muted-foreground mt-0.5 text-sm">{note}</p>}
      </div>
      {children}
    </section>
  )
}

function Tile({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="rounded-2xl border px-4 py-3.5">
      <dt className="text-muted-foreground text-[13px] font-medium">{label}</dt>
      <dd className="mt-1 text-[26px] leading-8 font-semibold break-words">{value}</dd>
      <dd className="text-muted-foreground mt-0.5 text-[13px]">{note}</dd>
    </div>
  )
}

/** The headline numbers. Recorded costs, estimates and free answers each have their own tile. */
function Overview({ summary }: { summary: AdminSummary }) {
  const { costs } = summary
  return (
    <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
      <Tile label="Users" value={String(summary.users)} note="Accounts, also switched off ones" />
      <Tile label="Documents" value={String(summary.documents)} note="Of all users, every status" />
      <Tile
        label="Storage used"
        value={formatStorage(summary.storage_bytes)}
        note="The uploaded files"
      />
      <Tile
        label="API cost, recorded"
        value={formatAmount(costs.recorded_usd)}
        note={`Known exactly, all time, ${formatCount(costs.model_calls, 'model call', 'model calls')}`}
      />
      <Tile
        label="Estimated, not confirmed"
        value={formatAmount(costs.estimated_usd)}
        note={`Upper limit for ${formatCount(costs.estimated_calls, 'call', 'calls')}. Not part of the recorded cost`}
      />
      <Tile
        label="Answers from the cache"
        value={String(costs.cache_hits)}
        note="Each cost $0. No model was asked"
      />
    </dl>
  )
}

interface GroupRow {
  key: string
  label: ReactNode
  documents: number
  size_bytes: number
}

function GroupTable({
  caption,
  first,
  rows,
}: {
  caption: string
  first: string
  rows: GroupRow[]
}) {
  return (
    <div className="overflow-x-auto rounded-2xl border">
      <table className="w-full text-left text-[15px]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className={HEAD_ROW}>
            <th scope="col" className={CELL}>
              {first}
            </th>
            <th scope="col" className={NUMBER}>
              Documents
            </th>
            <th scope="col" className={NUMBER}>
              Storage
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className={ROW}>
              <th scope="row" className={cn(CELL, 'font-medium')}>
                {row.label}
              </th>
              <td className={NUMBER}>{row.documents}</td>
              <td className={NUMBER}>{formatStorage(row.size_bytes)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function DocumentGroups({ summary }: { summary: AdminSummary }) {
  return (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
      <GroupTable
        caption="Documents and storage of each status"
        first="Status"
        rows={summary.by_status.map((group) => ({
          key: group.status,
          label: <DocumentStatusLabel document={group} />,
          documents: group.documents,
          size_bytes: group.size_bytes,
        }))}
      />
      <GroupTable
        caption="Documents and storage of each type"
        first="Type"
        rows={summary.by_type.map((group) => ({
          key: group.type,
          label: TYPE_NAMES[group.type],
          documents: group.documents,
          size_bytes: group.size_bytes,
        }))}
      />
    </div>
  )
}

interface MoreProps {
  query: {
    hasNextPage: boolean
    isFetchingNextPage: boolean
    isFetchNextPageError: boolean
    fetchNextPage: () => unknown
  }
  /** For example "users": "Load more users". */
  what: string
}

function More({ query, what }: MoreProps) {
  const { isFetchingNextPage } = query
  return (
    <>
      {query.isFetchNextPageError && <Alert kind="error">More {what} could not be loaded.</Alert>}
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
          {isFetchingNextPage ? 'Loading…' : `Load more ${what}`}
        </Button>
      )}
    </>
  )
}

function UserTable({ users }: { users: AdminUser[] }) {
  return (
    <div className="overflow-x-auto rounded-2xl border">
      <table aria-label="All users" className="w-full text-left text-[15px]">
        <thead>
          <tr className={HEAD_ROW}>
            <th scope="col" className={CELL}>
              User
            </th>
            <th scope="col" className={CELL}>
              Role
            </th>
            <th scope="col" className={CELL}>
              Joined
            </th>
            <th scope="col" className={NUMBER}>
              Documents
            </th>
            <th scope="col" className={NUMBER}>
              Storage
            </th>
            <th scope="col" className={NUMBER}>
              Recorded cost
            </th>
            <th scope="col" className={NUMBER}>
              Estimated
            </th>
          </tr>
        </thead>
        <tbody>
          {users.map((user) => (
            <tr key={user.id} className={ROW}>
              <th scope="row" className={cn(CELL, 'max-w-64 font-normal')}>
                <span dir="auto" className="block truncate font-medium" title={user.email}>
                  {user.full_name ?? user.email}
                </span>
                {user.full_name && (
                  <span className="text-muted-foreground block truncate text-[13px]">
                    {user.email}
                  </span>
                )}
              </th>
              <td className={cn(CELL, 'whitespace-nowrap')}>
                {ROLE_NAMES[user.role]}
                {!user.is_active && <span className="text-muted-foreground"> · switched off</span>}
              </td>
              <td className={cn(CELL, 'whitespace-nowrap')}>{formatDateTime(user.created_at)}</td>
              <td className={NUMBER}>{user.documents}</td>
              <td className={NUMBER}>{formatStorage(user.storage_bytes)}</td>
              <td className={NUMBER}>{formatAmount(user.recorded_usd)}</td>
              <td className={NUMBER}>{formatAmount(user.estimated_usd)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Users() {
  const query = useAdminUsers()
  return (
    <Loaded query={query} loading="Loading the users…" onlyMoreFailed={query.isFetchNextPageError}>
      {(data) => {
        const users = data.pages.flatMap(({ items }) => items)
        return (
          <>
            <p className="text-muted-foreground text-sm">
              {users.length} of {data.pages[0]?.total ?? users.length} shown, the newest first.
            </p>
            <UserTable users={users} />
            <More query={query} what="users" />
          </>
        )
      }}
    </Loaded>
  )
}

function DocumentTable({ documents }: { documents: AdminDocument[] }) {
  return (
    <div className="overflow-x-auto rounded-2xl border">
      <table aria-label="All documents" className="w-full text-left text-[15px]">
        <thead>
          <tr className={HEAD_ROW}>
            <th scope="col" className={CELL}>
              Owner
            </th>
            <th scope="col" className={CELL}>
              Type
            </th>
            <th scope="col" className={NUMBER}>
              Size
            </th>
            <th scope="col" className={CELL}>
              Status
            </th>
            <th scope="col" className={CELL}>
              Uploaded
            </th>
          </tr>
        </thead>
        <tbody>
          {documents.map((document) => (
            <tr key={document.id} className={ROW}>
              <th scope="row" className={cn(CELL, 'max-w-64 truncate font-medium')}>
                {document.owner_email}
              </th>
              <td className={CELL}>{TYPE_NAMES[document.type]}</td>
              <td className={NUMBER}>{formatFileSize(document.size_bytes)}</td>
              <td className={cn(CELL, 'whitespace-nowrap')}>
                <DocumentStatusLabel document={document} />
              </td>
              <td className={cn(CELL, 'whitespace-nowrap')}>
                {formatDateTime(document.created_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Documents() {
  const query = useAdminDocuments()
  return (
    <Loaded
      query={query}
      loading="Loading the documents…"
      onlyMoreFailed={query.isFetchNextPageError}
    >
      {(data) => {
        const documents = data.pages.flatMap(({ items }) => items)
        if (documents.length === 0) {
          return (
            <p className="text-muted-foreground text-sm">Nobody has uploaded a document yet.</p>
          )
        }
        return (
          <>
            <p className="text-muted-foreground text-sm">
              {documents.length} of {data.pages[0]?.total ?? documents.length} shown, the newest
              first.
            </p>
            <DocumentTable documents={documents} />
            <More query={query} what="documents" />
          </>
        )
      }}
    </Loaded>
  )
}

const CLEANUP_STATUS: Record<AdminCleanup['status'], string> = {
  pending: 'Waiting',
  confirming: 'Removed, not checked yet',
  failed: 'Failed',
}

/** A code of the server in plain words. An unknown one is shown as it is. */
const CLEANUP_PROBLEMS: Record<string, string> = {
  vectors_unavailable: 'ChromaDB did not answer',
  storage_unavailable: 'The file storage did not answer',
  document_busy: 'A worker is still processing the document',
  not_empty: 'Something was still there after removing',
  found_again: 'Something arrived after it was removed',
  document_exists: 'The document still exists: nothing was touched',
  too_slow: 'It took too long',
  unexpected: 'An unexpected error. See the log of the worker',
  worker_crashed: 'A worker died during the clean-up, more than once',
}

function CleanupTable({ items }: { items: AdminCleanup[] }) {
  return (
    <div className="overflow-x-auto rounded-2xl border">
      <table aria-label="Open clean-ups" className="w-full text-left text-[15px]">
        <thead>
          <tr className={HEAD_ROW}>
            <th scope="col" className={CELL}>
              Document ID
            </th>
            <th scope="col" className={CELL}>
              Status
            </th>
            <th scope="col" className={NUMBER}>
              Tries
            </th>
            <th scope="col" className={CELL}>
              Last problem
            </th>
            <th scope="col" className={CELL}>
              Recorded
            </th>
            <th scope="col" className={CELL}>
              Next try
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((item) => (
            <tr key={item.document_id} className={ROW}>
              <th
                scope="row"
                className={cn(CELL, 'font-mono text-[13px] font-normal whitespace-nowrap')}
              >
                {item.document_id}
              </th>
              <td
                className={cn(
                  CELL,
                  'whitespace-nowrap',
                  item.status === 'failed' && 'text-destructive font-semibold',
                )}
              >
                {CLEANUP_STATUS[item.status]}
              </td>
              <td className={NUMBER}>{item.attempts}</td>
              <td className={CELL}>
                {item.last_error ? (CLEANUP_PROBLEMS[item.last_error] ?? item.last_error) : '–'}
              </td>
              <td className={cn(CELL, 'whitespace-nowrap')}>{formatDateTime(item.created_at)}</td>
              <td className={cn(CELL, 'whitespace-nowrap')}>
                {/* A failed one is not tried again by itself. */}
                {item.status === 'failed' ? 'Never' : formatDateTime(item.next_attempt_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** What the worker still has to remove after deletions, and what it has given up. */
function CleanupList({ counts, items }: AdminCleanups) {
  const open = counts.pending + counts.confirming + counts.failed
  return (
    <>
      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Tile
          label="Waiting"
          value={String(counts.pending)}
          note="Files or vectors not removed yet"
        />
        <Tile
          label="Removed, not checked"
          value={String(counts.confirming)}
          note="A later look has to find nothing"
        />
        <Tile
          label="Failed"
          value={String(counts.failed)}
          note="Given up. Somebody has to look at these"
        />
        <Tile
          label="Removed and checked"
          value={String(counts.verified)}
          note="Found empty. Still looked at from time to time"
        />
      </dl>
      {counts.failed > 0 && (
        <Alert kind="error">
          {formatCount(counts.failed, 'clean-up has', 'clean-ups have')} failed. Files or vectors of
          deleted documents may still be stored. See docs/data-lifecycle.md for what to do.
        </Alert>
      )}
      {items.length === 0 ? (
        <p className="text-muted-foreground text-sm">Nothing is waiting to be removed.</p>
      ) : (
        <>
          <p className="text-muted-foreground text-sm">
            {items.length} of {open} shown. Failed ones first, then those that wait longest.
          </p>
          <CleanupTable items={items} />
        </>
      )}
    </>
  )
}

function Cleanups() {
  const query = useAdminCleanups()
  return (
    <Loaded query={query} loading="Loading the clean-ups…">
      {(data) => <CleanupList {...data} />}
    </Loaded>
  )
}

function Costs() {
  const query = useAdminDailyCosts()
  return (
    <Loaded query={query} loading="Loading the costs…">
      {({ days }) => <DailyCosts days={days} />}
    </Loaded>
  )
}

/**
 * Numbers about all accounts, for admins. Nothing here can change anything.
 *
 * The other parts are asked for only after the summary has arrived. So a user who is no
 * admin any more sees one message from the server, and not four.
 */
export function AdminPage() {
  usePageTitle('Admin')
  const summary = useAdminSummary()
  return (
    <PageCard className="overflow-y-auto pb-6">
      <PageTitle icon={<ChartIcon width={26} height={26} />}>Admin</PageTitle>
      <div className="mt-[22px] flex flex-col gap-8">
        <p className="text-muted-foreground text-sm">
          Read only. This page shows numbers and accounts. It never shows file names, the content of
          documents or chats.
        </p>
        <Loaded query={summary} loading="Loading the numbers…">
          {(data) => (
            <>
              <Section title="Overview">
                <Overview summary={data} />
              </Section>
              <Section
                title="API costs of the last 30 days"
                note="A bar is the recorded cost of one day in UTC. Estimates and answers from the cache are counted apart."
              >
                <Costs />
              </Section>
              <Section title="Documents by status and type">
                <DocumentGroups summary={data} />
              </Section>
              <Section title="Users">
                <Users />
              </Section>
              <Section
                title="Documents"
                note="Owner, type, size and status only. File names are not shown."
              >
                <Documents />
              </Section>
              <Section
                title="Clean-up after deleted documents"
                note="A deleted document is gone from the app at once. A worker removes its file and vectors afterwards. IDs only: no file names and no storage paths. A running upload also counts as waiting until it is saved."
              >
                <Cleanups />
              </Section>
            </>
          )}
        </Loaded>
      </div>
    </PageCard>
  )
}
