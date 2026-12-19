import { memo } from 'react'
import type { AnySource } from '@/api/types'
import { LayersIcon } from '@/components/icons'
import { Alert } from '@/components/ui/alert'
import { formatCost, formatMoment, formatSeconds } from '@/lib/format'
import { cn } from '@/lib/utils'
import { AgentSteps } from './AgentSteps.tsx'
import { AnswerText } from './AnswerText.tsx'
import type { Exchange } from './chat-context.ts'
import { CopyButton } from './CopyButton.tsx'
import { DownloadReportButton } from './DownloadReportButton.tsx'
import { describeSource, getShortPlace, getSourceName } from './sources.ts'

const AVATAR =
  'bg-secondary flex size-10 shrink-0 items-center justify-center rounded-full font-bold max-sm:hidden'

function Question({ text, askedAt, initials }: { text: string; askedAt: Date; initials: string }) {
  return (
    <div className="flex items-start gap-3.5">
      <span aria-hidden="true" className={AVATAR}>
        {initials}
      </span>
      <div className="min-w-0 flex-1">
        <h2 className="sr-only">Your question</h2>
        <p
          dir="auto"
          className="bg-secondary rounded-2xl px-[18px] py-3.5 leading-normal break-words whitespace-pre-wrap"
        >
          {text}
        </p>
        <p className="text-muted-foreground mt-1.5 text-right text-[13px] leading-4">
          {formatMoment(askedAt)}
        </p>
      </div>
    </div>
  )
}

function Metrics({ result }: { result: NonNullable<Exchange['result']> }) {
  const { metrics, answeredAt, model } = result
  return (
    <p className="text-muted-foreground ml-auto flex flex-wrap justify-end gap-x-1.5 text-right text-[13px]">
      {model && (
        <>
          <span title="The model that wrote this answer">{model}</span>
          <span aria-hidden="true">·</span>
        </>
      )}
      {metrics && (
        <>
          <span title="Time until the answer was complete">{formatSeconds(metrics.latencyMs)}</span>
          <span aria-hidden="true">·</span>
          {metrics.cached && (
            <>
              <span title="You asked this before about the same documents. This is the saved answer, and no model was asked.">
                Cached
              </span>
              <span aria-hidden="true">·</span>
            </>
          )}
          {metrics.costUsd === null ? (
            <span>Cost not available</span>
          ) : (
            <span title="Recorded by DocuMind from the used tokens and the list prices">
              {metrics.isEstimate && '≈ '}
              {formatCost(metrics.costUsd)}
            </span>
          )}
          <span aria-hidden="true">·</span>
        </>
      )}
      <span>{formatMoment(answeredAt)}</span>
    </p>
  )
}

interface SourceChipsProps {
  sources: AnySource[]
  onCite: (number: number) => void
}

function SourceChips({ sources, onCite }: SourceChipsProps) {
  return (
    <ul aria-label="Sources of this answer" className="flex flex-wrap gap-3 sm:ml-[54px]">
      {sources.map((source) => (
        <li key={source.number} className="max-w-full">
          <button
            type="button"
            aria-label={describeSource(source)}
            onClick={() => onCite(source.number)}
            className="hover:bg-secondary flex max-w-full items-center gap-2.5 rounded-xl border px-3.5 py-2 text-sm font-medium"
          >
            <span className="bg-secondary flex size-[26px] shrink-0 items-center justify-center rounded-full font-bold">
              {source.number}
            </span>
            <span className="truncate">{getSourceName(source)}</span>
            {getShortPlace(source) && (
              <span className="bg-muted text-muted-foreground shrink-0 rounded-md px-2 py-0.5 text-[13px]">
                {getShortPlace(source)}
              </span>
            )}
          </button>
        </li>
      ))}
    </ul>
  )
}

/** What a running answer is waiting for. */
function getProgress({ answer, steps }: Exchange): string {
  if (answer) return 'Writing…'
  if (!steps) return 'Searching your documents…'
  // The agent sends its answer in one piece at the end, so there is nothing to show yet.
  return steps.length === 0
    ? 'The agent is working. This can take up to a minute…'
    : 'The agent is working on the next step…'
}

interface ExchangeViewProps {
  exchange: Exchange
  initials: string
  onCite: (exchangeId: string, number: number) => void
}

/** memo: typing the next question must not draw all old answers again. */
export const ExchangeView = memo(function ExchangeView({
  exchange,
  initials,
  onCite,
}: ExchangeViewProps) {
  const { id, question, askedAt, answer, status, problem, steps, result } = exchange
  const sources = result?.sources ?? []
  const isReport = result?.report ?? false
  const cite = (number: number) => onCite(id, number)

  return (
    <li className="flex flex-col gap-3.5">
      <Question text={question} askedAt={askedAt} initials={initials} />
      <div className="flex items-start gap-3.5">
        <span aria-hidden="true" className={AVATAR}>
          <LayersIcon width={22} height={22} strokeWidth={2} />
        </span>
        <div
          className={cn(
            'flex min-w-0 flex-1 flex-col gap-3 rounded-2xl border px-5 py-4 leading-[1.55]',
            result?.refused && 'bg-muted',
          )}
        >
          <h2 className="sr-only">Answer</h2>
          {steps && <AgentSteps steps={steps} isRunning={status === 'running'} />}
          {answer && (
            <AnswerText text={answer} sources={sources} onCite={cite} isReport={isReport} />
          )}
          {status === 'running' && (
            <p className="text-muted-foreground animate-pulse motion-reduce:animate-none">
              {getProgress(exchange)}
            </p>
          )}
          {status === 'stopped' && (
            <p className="text-muted-foreground text-sm">
              You stopped this answer. It may still count towards your daily limit.
            </p>
          )}
          {status === 'failed' && <Alert kind="error">{problem}</Alert>}
          {result?.textRemoved && (
            // The server shows only text that names a source. This says that it cut some.
            <p className="text-muted-foreground border-l-2 pl-3 text-sm">
              Part of this answer named no source and was removed. The answer may be incomplete.
            </p>
          )}
          {result?.refused && (
            <p className="text-muted-foreground text-sm">
              Try other words, or upload a document that covers it.
            </p>
          )}
          {result && (
            <div className="flex items-center gap-1.5">
              {/* A report has its own list of sources, so nothing is added to the copy. */}
              {!result.refused && <CopyButton answer={answer} sources={isReport ? [] : sources} />}
              {isReport && <DownloadReportButton report={answer} writtenAt={result.answeredAt} />}
              <Metrics result={result} />
            </div>
          )}
        </div>
      </div>
      {sources.length > 0 && <SourceChips sources={sources} onCite={cite} />}
    </li>
  )
})
