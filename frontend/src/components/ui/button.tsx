import { cva, type VariantProps } from 'class-variance-authority'
import { forwardRef, type ButtonHTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'inline-flex shrink-0 items-center justify-center gap-3 font-semibold aria-disabled:cursor-default aria-disabled:opacity-60',
  {
    variants: {
      variant: {
        primary: 'bg-primary text-primary-foreground hover:bg-primary/90',
        outline: 'bg-card hover:bg-secondary border',
        soft: 'bg-secondary hover:bg-border',
        ghost: 'hover:bg-secondary bg-transparent',
      },
      size: {
        large: 'h-[52px] rounded-[14px] px-5 text-[17px]', // "New Chat" in the design
        form: 'h-[50px] rounded-xl px-4 text-base', // login and registration
        medium: 'h-11 rounded-xl px-4 text-[15px]', // the model selector
        icon: 'size-10 rounded-xl',
        small: 'h-9 rounded-lg px-2.5 text-[13px]', // "Show" in a password field
      },
    },
    defaultVariants: { variant: 'primary', size: 'large' },
  },
)

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof buttonVariants>

// forwardRef: menus and dialogs need the real button, for example to give the focus back.
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { className, variant, size, type = 'button', ...props },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
    />
  )
})
