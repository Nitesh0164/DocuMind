import { cva, type VariantProps } from 'class-variance-authority'
import type { ButtonHTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

const buttonVariants = cva(
  'inline-flex shrink-0 items-center justify-center gap-3 font-semibold aria-disabled:cursor-default aria-disabled:opacity-60',
  {
    variants: {
      variant: {
        primary: 'bg-primary text-primary-foreground hover:bg-primary/90',
        outline: 'bg-card hover:bg-secondary border',
        ghost: 'hover:bg-secondary bg-transparent',
      },
      size: {
        large: 'h-[52px] rounded-[14px] px-5 text-[17px]', // "New Chat" in the design
        medium: 'h-11 rounded-xl px-4 text-[15px]', // the model selector
      },
    },
    defaultVariants: { variant: 'primary', size: 'large' },
  },
)

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof buttonVariants>

export function Button({ className, variant, size, type = 'button', ...props }: ButtonProps) {
  return (
    <button type={type} className={cn(buttonVariants({ variant, size }), className)} {...props} />
  )
}
