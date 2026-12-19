import type { AnySource } from '@/api/types'
import { cn } from '@/lib/utils'
import { parseAnswer, type Inline } from './answer-format.ts'
import { describeSource } from './sources.ts'

interface AnswerTextProps {
  text: string
  /** Empty while the answer is written, because the server sends them at the end. */
  sources: AnySource[]
  onCite: (number: number) => void
  /** The text is a report from the server: see answer-format.ts. */
  isReport?: boolean
}

const CHIP = 'bg-secondary rounded-md px-[7px] py-px text-[13px] leading-4 font-semibold'

/** React escapes every text. There is no HTML here, on purpose: see answer-format.ts. */
export function AnswerText({ text, sources, onCite, isReport = false }: AnswerTextProps) {
  function renderInline(content: Inline[]) {
    return content.map((part, index) => {
      if (part.kind === 'text') {
        return part.isBold ? <strong key={index}>{part.text}</strong> : part.text
      }
      const source = sources.find(({ number }) => number === part.number)
      if (!source) {
        return (
          <span key={index} className={CHIP}>
            [{part.number}]
          </span>
        )
      }
      return (
        <button
          key={index}
          type="button"
          aria-label={describeSource(source)}
          title={describeSource(source)}
          onClick={() => onCite(part.number)}
          className={cn(CHIP, 'hover:bg-border')}
        >
          [{part.number}]
        </button>
      )
    })
  }

  return (
    // dir="auto": Arabic and Hebrew start at the right.
    <div dir="auto" className="flex flex-col gap-3 break-words">
      {parseAnswer(text, isReport).map((block, index) => {
        if (block.kind === 'list') {
          return (
            <ul key={index} className="flex flex-col gap-2.5">
              {block.items.map(({ label, content }, item) => (
                <li key={item} className="flex gap-3">
                  {label ? (
                    <span className="bg-secondary flex h-7 min-w-7 shrink-0 items-center justify-center rounded-full px-1 text-sm font-bold">
                      {label}
                    </span>
                  ) : (
                    <span aria-hidden="true" className="w-3 shrink-0 text-center">
                      •
                    </span>
                  )}
                  <p className="min-w-0 flex-1">{renderInline(content)}</p>
                </li>
              ))}
            </ul>
          )
        }
        return (
          <p
            key={index}
            className={cn('whitespace-pre-line', block.kind === 'heading' && 'font-semibold')}
          >
            {renderInline(block.content)}
          </p>
        )
      })}
    </div>
  )
}
