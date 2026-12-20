import type { FormEvent, ReactNode } from 'react'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

interface AuthFormProps {
  title: string
  subtitle: string
  /** Shown above the fields, for example after a login has expired. */
  notice?: string
  error?: string
  isPending: boolean
  submitLabel: string
  pendingLabel: string
  onSubmit: (event: FormEvent) => void
  /** Another way to log in, below the button of the form. */
  alternative?: ReactNode
  /** The link to the other page. */
  footer: ReactNode
  className: string
  children: ReactNode
}

/** The left half of login and registration: everything around the fields. */
export function AuthForm({
  title,
  subtitle,
  notice,
  error,
  isPending,
  submitLabel,
  pendingLabel,
  onSubmit,
  alternative,
  footer,
  className,
  children,
}: AuthFormProps) {
  return (
    // noValidate: our own messages instead of the bubbles of the browser.
    <form noValidate onSubmit={onSubmit} className={cn('flex w-full flex-col', className)}>
      <div>
        <h1 className="text-[32px] leading-[1.2] font-bold tracking-[-0.02em]">{title}</h1>
        <p className="text-muted-foreground mt-2">{subtitle}</p>
      </div>
      {notice && <Alert kind="info">{notice}</Alert>}
      {error && <Alert kind="error">{error}</Alert>}
      {children}
      {/* aria-disabled and not disabled: a disabled button would lose the focus. */}
      <Button type="submit" size="form" aria-disabled={isPending}>
        {isPending ? pendingLabel : submitLabel}
      </Button>
      {alternative}
      <p className="text-muted-foreground mt-1 text-center text-[15px]">{footer}</p>
    </form>
  )
}
