// The icons of the approved design. They are decoration: the text next to an icon, or the
// label of its button, says what it means.

import type { ReactNode, SVGProps } from 'react'

type IconProps = SVGProps<SVGSVGElement>

function Icon({ children, ...props }: IconProps & { children: ReactNode }) {
  return (
    <svg
      width="20"
      height="20"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      {children}
    </svg>
  )
}

export function LayersIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M12 2 2 7l10 5 10-5-10-5z" />
      <path d="m2 17 10 5 10-5" />
      <path d="m2 12 10 5 10-5" />
    </Icon>
  )
}

export function CheckIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M20 6 9 17l-5-5" />
    </Icon>
  )
}

/** The outline of a file, in red. The label is its type: "PDF". */
export function FileIcon({ label, ...props }: IconProps & { label?: string }) {
  return (
    <svg width="26" height="30" viewBox="0 0 26 30" aria-hidden="true" {...props}>
      <path
        d="M3 1h14l8 8v18a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V3a2 2 0 0 1 2-2z"
        fill="none"
        stroke="#D9473F"
        strokeWidth={label ? 1.6 : 1.8}
      />
      {label && (
        <text x="13" y="22" textAnchor="middle" fontSize="7" fontWeight="700" fill="#D9473F">
          {label}
        </text>
      )}
    </svg>
  )
}

export function UploadIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M12 15V3m0 0L7 8m5-5 5 5" />
      <path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />
    </Icon>
  )
}

export function ChevronDownIcon(props: IconProps) {
  return (
    <Icon strokeWidth="2" {...props}>
      <path d="m6 9 6 6 6-6" />
    </Icon>
  )
}

export function CloseIcon(props: IconProps) {
  return (
    <Icon strokeWidth="2" {...props}>
      <path d="M18 6 6 18M6 6l12 12" />
    </Icon>
  )
}

/** Not in the design, which shows no phone. */
export function MenuIcon(props: IconProps) {
  return (
    <Icon strokeWidth="2" {...props}>
      <path d="M4 6h16M4 12h16M4 18h16" />
    </Icon>
  )
}
