import type { ChatStep } from '@/api/types'
import { CheckIcon, CloseIcon } from '@/components/icons'
import { getToolName } from './steps.ts'

interface AgentStepsProps {
  steps: ChatStep[]
  /** More steps can follow. */
  isRunning: boolean
}

/**
 * What the agent did on the way to its answer. The same for a running answer and a saved
 * one.
 *
 * Every text here is written by the server: the name of the tool and one sentence about
 * it. Nothing that the model wrote and nothing from a document or a web page.
 */
export function AgentSteps({ steps, isRunning }: AgentStepsProps) {
  return (
    <section aria-label="Steps of the agent" className="text-muted-foreground text-[13px]">
      <h3 className="font-semibold">Agent</h3>
      {steps.length === 0 && !isRunning && <p className="mt-1">It used no tools.</p>}
      {steps.length > 0 && (
        <ol className="mt-1.5 flex flex-col gap-1.5">
          {steps.map((step) => (
            <li key={step.number} className="flex items-start gap-2 leading-5">
              {step.ok ? (
                <CheckIcon width={16} height={16} className="text-success mt-0.5 shrink-0" />
              ) : (
                <CloseIcon width={16} height={16} className="text-destructive mt-0.5 shrink-0" />
              )}
              <p className="min-w-0 flex-1 break-words">
                <span className="text-foreground font-semibold">{getToolName(step.tool)}</span>
                {!step.ok && <span className="text-destructive font-medium"> did not work</span>}
                {': '}
                {step.note}
              </p>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
