import { useId, useState, type ReactNode, type Ref } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'

interface FieldProps {
  label: string
  name: string
  value: string
  onChange: (value: string) => void
  inputRef: Ref<HTMLInputElement>
  placeholder: string
  /** Tells browsers and password managers what belongs here. */
  autoComplete: string
  /** The error takes the place of the hint. */
  hint?: string
  error?: string
  /** Between the input and the hint. */
  children?: ReactNode
}

interface TextFieldProps extends FieldProps {
  type?: 'text' | 'email' | 'password'
  className?: string
  /** Lies on top of the input, at its right end. */
  button?: ReactNode
}

export function TextField({
  label,
  onChange,
  inputRef,
  hint,
  error,
  children,
  button,
  ...input
}: TextFieldProps) {
  const id = useId()
  const text = error ?? hint
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold">
        {label}
      </label>
      <div className="relative">
        <Input
          {...input}
          ref={inputRef}
          id={id}
          required
          onChange={(event) => onChange(event.target.value)}
          aria-invalid={error !== undefined}
          // Screen readers read this text together with the field.
          aria-describedby={text && `${id}-text`}
        />
        {button}
      </div>
      {children}
      {text && (
        <p
          id={`${id}-text`}
          className={cn(
            'text-[13px]',
            error ? 'text-destructive font-medium' : 'text-muted-foreground',
          )}
        >
          {text}
        </p>
      )}
    </div>
  )
}

/** A password that can be shown, to check what was typed. */
export function PasswordField(props: FieldProps) {
  const [isVisible, setIsVisible] = useState(false)
  return (
    <TextField
      {...props}
      type={isVisible ? 'text' : 'password'}
      className="pr-16"
      button={
        <Button
          variant="soft"
          size="small"
          aria-label={isVisible ? 'Hide password' : 'Show password'}
          onClick={() => setIsVisible(!isVisible)}
          className="absolute top-1.5 right-1.5"
        >
          {isVisible ? 'Hide' : 'Show'}
        </Button>
      }
    />
  )
}
