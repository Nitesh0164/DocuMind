import { useLayoutEffect, useRef, type FormEvent, type KeyboardEvent } from 'react'
import type { ChatModel, ModelChoice } from '@/api/types'
import { PaperclipIcon, SendIcon, StopIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { DEMO_HINT } from '@/features/auth/auth-context'
import { useUploads } from '@/features/documents/upload-context'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { useChat } from './chat-context.ts'
import { canBeAsked, countExcess, MAX_QUESTION_LENGTH } from './question.ts'

interface ModelPickerProps {
  models: ChatModel[]
  value: ModelChoice
  onChange: (model: ModelChoice) => void
}

function describe({ name, local, experimental }: ChatModel): string {
  if (experimental) return `${name} (experimental)`
  return local ? `${name} (on this server, free, slower)` : name
}

/**
 * A plain <select>: the browser gives it the keyboard, the screen reader and the phone UI.
 *
 * The server decides who gets which model. This only shows what it offers.
 */
function ModelPicker({ models, value, onChange }: ModelPickerProps) {
  const isExperimental = models.some(({ id, experimental }) => id === value && experimental)
  return (
    <div className="text-muted-foreground mt-2 text-center text-[13px]">
      <label className="flex items-center justify-center gap-2">
        Model
        <select
          value={value}
          onChange={(event) => onChange(event.target.value as ModelChoice)}
          aria-describedby={isExperimental ? 'model-warning' : undefined}
          className="bg-card text-foreground max-w-full rounded-md border px-2 py-1"
        >
          {models.map((model) => (
            <option key={model.id} value={model.id}>
              {describe(model)}
            </option>
          ))}
        </select>
      </label>
      {isExperimental && (
        <p id="model-warning" className="text-destructive mt-1 font-medium">
          Experimental, for developers: this model has not passed the quality check. It is slow,
          and its answers and citations can be wrong.
        </p>
      )}
    </div>
  )
}

const CHECKBOX = 'accent-foreground size-4 shrink-0'

/**
 * The agent, and its one web search. Both are off until the user ticks them, and the
 * second one can only be seen while the first one is on.
 *
 * Plain checkboxes, for the same reason as the plain <select> above.
 */
function AgentOptions() {
  const { agentOffer, canUseAgent, agentMode, setAgentMode, webSearch, setWebSearch } = useChat()
  return (
    <div className="text-muted-foreground mt-2 flex flex-wrap items-center justify-center gap-x-5 gap-y-1.5 text-[13px]">
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={agentMode}
          disabled={!canUseAgent}
          onChange={(event) => setAgentMode(event.target.checked)}
          className={CHECKBOX}
        />
        Agent mode
        {!canUseAgent && ' (works with the default model only)'}
      </label>
      {agentMode && agentOffer.webSearch && (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={webSearch}
            onChange={(event) => setWebSearch(event.target.checked)}
            className={CHECKBOX}
          />
          Allow one web search for this question
        </label>
      )}
    </div>
  )
}

const NORMAL_HINT = 'Each answer ignores your earlier questions.'
const AGENT_HINT =
  'The agent works in steps. It can take up to a minute and costs more than a normal answer.'
const WEB_HINT =
  'Only words from your question are sent to the web search, never text from your documents.'

/** The input at the bottom. */
export function Composer({ chatId, isCurrent }: { chatId: string | null; isCurrent: boolean }) {
  const { current, draft, setDraft, models, model, setModel, ask, stop, isAnswering } = useChat()
  const { agentOffer, agentMode, webSearch } = useChat()
  /** An answer is being written in another chat. */
  const mustWait = isAnswering && !isCurrent
  const { canUpload, openFilePicker } = useUploads()
  const input = useRef<HTMLTextAreaElement>(null)
  const excess = countExcess(draft)
  const hasRoom = useMediaQuery('(min-width: 1024px)') // for the long placeholder

  // Grows with the text. The maximum height is in the CSS below.
  useLayoutEffect(() => {
    const element = input.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${element.scrollHeight}px`
  }, [draft])

  function handleSubmit(event: FormEvent): void {
    event.preventDefault()
    ask(chatId)
  }

  function handleKeyDown(event: KeyboardEvent): void {
    // While somebody writes Japanese or Chinese, Enter only confirms a word.
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    ask(chatId)
  }

  return (
    <form onSubmit={handleSubmit}>
      <div className="bg-card has-[textarea:focus-visible]:outline-foreground flex items-end gap-1 rounded-2xl border py-2 pr-2 pl-2.5 has-[textarea:focus-visible]:outline-2 sm:gap-3">
        <Button
          variant="ghost"
          size="icon"
          aria-label="Upload files"
          aria-disabled={!canUpload}
          title={canUpload ? 'Upload PDF, PNG, JPG or MP4 files' : DEMO_HINT}
          onClick={openFilePicker}
          className="text-muted-foreground my-0.5"
        >
          <PaperclipIcon />
        </Button>
        <textarea
          ref={input}
          rows={1}
          // After "New Chat". Not on the first visit, where phones would open the keyboard.
          autoFocus={current.isNew && current.key !== 'new-0'}
          aria-label="Ask a question"
          aria-invalid={excess > 0}
          aria-describedby="question-hint"
          placeholder={hasRoom ? 'Ask a question about your documents…' : 'Ask a question…'}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={handleKeyDown}
          className="placeholder:text-muted-foreground max-h-40 min-w-0 flex-1 resize-none self-center bg-transparent py-2 text-base outline-none"
        />
        {isAnswering && isCurrent ? (
          // The keys make them two buttons. So the focus cannot slip from "Send" to "Stop".
          <Button
            key="stop"
            size="medium"
            aria-label="Stop the answer"
            title="Stop the answer"
            onClick={stop}
            className="w-14 px-0"
          >
            <StopIcon />
          </Button>
        ) : (
          <Button
            key="send"
            type="submit"
            size="medium"
            aria-label="Send"
            aria-disabled={mustWait || !canBeAsked(draft)}
            className="w-14 px-0 aria-disabled:opacity-100"
          >
            <SendIcon />
          </Button>
        )}
      </div>
      <p id="question-hint" className="text-muted-foreground mt-2 text-center text-[13px]">
        {excess > 0 ? (
          <span className="text-destructive font-medium">
            The question is too long: {MAX_QUESTION_LENGTH + excess} of {MAX_QUESTION_LENGTH}{' '}
            characters.
          </span>
        ) : mustWait ? (
          'Wait until the answer in your other chat is complete.'
        ) : agentMode ? (
          `${AGENT_HINT} ${webSearch ? WEB_HINT : NORMAL_HINT}`
        ) : (
          NORMAL_HINT
        )}
      </p>
      {/* Only if the server offers the agent. Else the page is as it always was. */}
      {agentOffer.agent && <AgentOptions />}
      {/* Only if the server offers more than one. Else nobody has to think about models. */}
      {models.length > 1 && <ModelPicker models={models} value={model} onChange={setModel} />}
    </form>
  )
}
