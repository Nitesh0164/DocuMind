import { useState } from 'react'
import type { AdminDailyCosts } from '@/api/types'
import { formatAmount, formatCount, formatDay } from '@/lib/format'
import { cn } from '@/lib/utils'

const CELL = 'px-4 py-2.5'
const NUMBER = cn(CELL, 'text-right tabular-nums')

/** Everything about one day in one line. The three kinds of numbers are never added up. */
function describe(day: AdminDailyCosts): string {
  return [
    `${formatDay(day.day)}: ${formatAmount(day.recorded_usd)} recorded`,
    `up to ${formatAmount(day.estimated_usd)} estimated`,
    formatCount(day.model_calls, 'model call', 'model calls'),
    `${formatCount(day.cache_hits, 'answer', 'answers')} from the cache ($0)`,
  ].join(' · ')
}

/**
 * One bar for each day, the oldest on the left. A bar is the recorded cost only: an
 * estimate is an upper limit and not a cost, so it is not drawn on top of it.
 */
function Bars({ days }: { days: AdminDailyCosts[] }) {
  const [shown, setShown] = useState<AdminDailyCosts | null>(null)
  const oldestFirst = [...days].reverse()
  const first = oldestFirst[0]
  const middle = oldestFirst[Math.floor(oldestFirst.length / 2)]
  const highest = Math.max(...days.map((day) => Number(day.recorded_usd)))

  if (highest === 0) {
    return (
      <p className="text-muted-foreground text-sm">
        No cost was recorded on these days, so there is nothing to draw.
      </p>
    )
  }
  return (
    <div>
      {/* Decoration for people who point at a bar. The table below has the same numbers. */}
      <p aria-hidden="true" className="text-soft-foreground min-h-10 text-[13px] sm:min-h-5">
        {shown ? describe(shown) : 'Point at a bar to see the numbers of that day.'}
      </p>
      <div className="mt-2 flex gap-2.5">
        <div
          aria-hidden="true"
          className="text-muted-foreground flex h-36 flex-col justify-between text-right text-xs tabular-nums"
        >
          <span>{formatAmount(String(highest))}</span>
          <span>$0</span>
        </div>
        <div className="min-w-0 flex-1">
          <div
            role="img"
            aria-label={`Recorded cost of each of the last ${days.length} days. The table below has the numbers.`}
            onPointerLeave={() => setShown(null)}
            className="flex h-36 border-b"
          >
            {oldestFirst.map((day) => {
              const cost = Number(day.recorded_usd)
              return (
                // The whole column answers to the pointer, so a low bar is easy to hit too.
                <div
                  key={day.day}
                  data-day={day.day}
                  onPointerEnter={() => setShown(day)}
                  onPointerDown={() => setShown(day)}
                  className={cn(
                    'flex h-full flex-1 items-end justify-center px-px',
                    shown?.day === day.day && 'bg-secondary',
                  )}
                >
                  {cost > 0 && (
                    <div
                      className="bg-chart w-full max-w-6 rounded-t-[4px]"
                      style={{ height: `${(cost / highest) * 100}%`, minHeight: 2 }}
                    />
                  )}
                </div>
              )
            })}
          </div>
          <div
            aria-hidden="true"
            className="text-muted-foreground mt-1.5 flex justify-between text-xs"
          >
            <span>{first && formatDay(first.day)}</span>
            <span>{middle && formatDay(middle.day)}</span>
            <span>Today</span>
          </div>
        </div>
      </div>
    </div>
  )
}

function Numbers({ days }: { days: AdminDailyCosts[] }) {
  const busy = days.filter((day) => day.model_calls > 0 || day.cache_hits > 0)
  if (busy.length === 0) {
    return <p className="text-muted-foreground mt-3 text-sm">No model was asked on these days.</p>
  }
  return (
    <div className="mt-3 overflow-x-auto rounded-2xl border">
      <table className="w-full text-left text-[15px]">
        <caption className="sr-only">
          Costs of each day with at least one call. Days are days in UTC.
        </caption>
        <thead>
          <tr className="text-muted-foreground border-b text-[13px] [&>th]:font-medium">
            <th scope="col" className={CELL}>
              Day
            </th>
            <th scope="col" className={NUMBER}>
              Recorded
            </th>
            <th scope="col" className={NUMBER}>
              Estimated (upper limit)
            </th>
            <th scope="col" className={NUMBER}>
              Model calls
            </th>
            <th scope="col" className={NUMBER}>
              From the cache ($0)
            </th>
          </tr>
        </thead>
        <tbody>
          {busy.map((day) => (
            <tr key={day.day} className="border-b last:border-b-0">
              <th scope="row" className={cn(CELL, 'font-medium whitespace-nowrap')}>
                {formatDay(day.day)}
              </th>
              <td className={NUMBER}>{formatAmount(day.recorded_usd)}</td>
              <td className={NUMBER}>{formatAmount(day.estimated_usd)}</td>
              <td className={NUMBER}>{day.model_calls}</td>
              <td className={NUMBER}>{day.cache_hits}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** The costs of the last days: a bar for each day, and a table with every number. */
export function DailyCosts({ days }: { days: AdminDailyCosts[] }) {
  return (
    <div>
      <Bars days={days} />
      <details className="mt-4">
        <summary className="cursor-pointer text-[15px] font-semibold">Numbers of each day</summary>
        <Numbers days={days} />
      </details>
    </div>
  )
}
