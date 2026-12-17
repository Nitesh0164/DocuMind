import { useMutation } from '@tanstack/react-query'
import { useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import type { Credentials } from '@/api/auth'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { getFieldErrors, hasErrors, type FieldErrors } from './validation.ts'

interface FieldProps {
  id: string
  label: string
  /** The error takes the place of the hint. The input names this text in aria-describedby. */
  hint?: string
  error?: string
  children: ReactNode
}

function Field({ id, label, hint, error, children }: FieldProps) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-[15px] font-semibold">
        {label}
      </label>
      {children}
      {(error ?? hint) && (
        <p
          id={`${id}-text`}
          className={cn(
            'text-[13px]',
            error ? 'text-destructive font-medium' : 'text-muted-foreground',
          )}
        >
          {error ?? hint}
        </p>
      )}
    </div>
  )
}

interface AuthFormProps {
  submitLabel: string
  pendingLabel: string
  initialEmail?: string
  passwordHint?: string
  /** Tells password managers whether to fill in a password or to suggest a new one. */
  passwordKind: 'current-password' | 'new-password'
  validate: (credentials: Credentials) => FieldErrors
  onSubmit: (credentials: Credentials) => Promise<unknown>
}

/** The email and password form of the login and the registration. */
export function AuthForm({
  submitLabel,
  pendingLabel,
  initialEmail = '',
  passwordHint,
  passwordKind,
  validate,
  onSubmit,
}: AuthFormProps) {
  const emailId = useId()
  const passwordId = useId()
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const [email, setEmail] = useState(initialEmail)
  const [password, setPassword] = useState('')
  const [isPasswordVisible, setIsPasswordVisible] = useState(false)
  const [errors, setErrors] = useState<FieldErrors>({})

  function showErrors(next: FieldErrors): void {
    setErrors(next)
    // Take the user to the first problem. The screen reader then reads the field and its error.
    if (next.email) emailRef.current?.focus()
    else if (next.password) passwordRef.current?.focus()
  }

  const submission = useMutation({
    mutationFn: onSubmit,
    onError: (error) => showErrors(getFieldErrors(error)),
  })
  const generalError =
    submission.error && !hasErrors(getFieldErrors(submission.error))
      ? submission.error.message
      : null

  function handleSubmit(event: FormEvent): void {
    event.preventDefault() // the browser would reload the page
    if (submission.isPending) return // a double click must not send it twice
    submission.reset()
    const credentials = { email: email.trim(), password }
    const problems = validate(credentials)
    showErrors(problems)
    if (!hasErrors(problems)) submission.mutate(credentials)
  }

  return (
    // noValidate: our own messages instead of the bubbles of the browser.
    <form noValidate onSubmit={handleSubmit} className="flex flex-col gap-5">
      {generalError && <Alert kind="error">{generalError}</Alert>}

      <Field id={emailId} label="Email" error={errors.email}>
        <Input
          ref={emailRef}
          id={emailId}
          type="email"
          name="email"
          autoComplete="username"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          aria-invalid={errors.email !== undefined}
          aria-describedby={errors.email && `${emailId}-text`}
        />
      </Field>

      <Field id={passwordId} label="Password" hint={passwordHint} error={errors.password}>
        <div className="relative">
          <Input
            ref={passwordRef}
            id={passwordId}
            type={isPasswordVisible ? 'text' : 'password'}
            name="password"
            autoComplete={passwordKind}
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            aria-invalid={errors.password !== undefined}
            aria-describedby={(errors.password ?? passwordHint) && `${passwordId}-text`}
            className="pr-20"
          />
          <Button
            variant="ghost"
            size="medium"
            aria-label={isPasswordVisible ? 'Hide password' : 'Show password'}
            onClick={() => setIsPasswordVisible(!isPasswordVisible)}
            className="absolute top-0.5 right-0.5 px-3 text-sm"
          >
            {isPasswordVisible ? 'Hide' : 'Show'}
          </Button>
        </div>
      </Field>

      {/* aria-disabled and not disabled: a disabled button would lose the focus. */}
      <Button type="submit" aria-disabled={submission.isPending} className="mt-1 w-full">
        {submission.isPending ? pendingLabel : submitLabel}
      </Button>
    </form>
  )
}
