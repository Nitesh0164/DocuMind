import { cn } from '@/lib/utils'
import { rateNewPassword } from './password-strength.ts'

interface PasswordStrengthMeterProps {
  password: string
  /** Name and email: easy to guess inside of a password. */
  personal: string[]
}

export function PasswordStrengthMeter({ password, personal }: PasswordStrengthMeterProps) {
  const { bars, label } = rateNewPassword(password, personal)
  return (
    <div className="mt-1 text-[13px] font-medium">
      <div aria-hidden="true" className="flex gap-1.5">
        {[1, 2, 3, 4].map((bar) => (
          <span
            key={bar}
            className={cn('h-1 flex-1 rounded-[2px]', bar <= bars ? 'bg-primary' : 'bg-border')}
          />
        ))}
      </div>
      {/* Always there, even if empty: screen readers announce only what changes inside. */}
      <p role="status">
        {label && <span className="mt-1.5 block">Password strength: {label}</span>}
      </p>
    </div>
  )
}
