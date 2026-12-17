import { forwardRef, type InputHTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className, ...props }, ref) {
    return (
      <input
        ref={ref}
        // 16px: with a smaller text, iPhones zoom into the page when the field is tapped.
        className={cn(
          'border-input bg-card placeholder:text-muted-foreground aria-invalid:border-destructive h-12 w-full min-w-0 rounded-xl border px-3.5 text-base',
          className,
        )}
        {...props}
      />
    )
  },
)
