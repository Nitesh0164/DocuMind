import { CheckIcon, FileIcon } from '@/components/icons'

// Only what works today. Videos come with Phase 6.2, and then also into these texts.

function PanelTitle({ label, children }: { label: string; children: string }) {
  return (
    <div>
      <p className="text-muted-foreground mb-3 text-[13px] font-semibold tracking-[0.08em] uppercase">
        {label}
      </p>
      <h2 className="max-w-[480px] text-4xl leading-[1.2] font-bold tracking-[-0.02em]">
        {children}
      </h2>
    </div>
  )
}

const PROMISES = [
  'All your PDFs and images in one search',
  'Every answer cites its source',
  'Your documents stay private to your account',
]

export function LoginPanel() {
  return (
    <div className="flex flex-col gap-8">
      <PanelTitle label="AI document research assistant">
        Ask your files anything. Get answers with exact sources.
      </PanelTitle>

      {/* True, and on this page of this file: see sample_data/security-policy.pdf. */}
      <figure className="bg-card flex max-w-[480px] flex-col gap-3.5 rounded-[18px] border p-5">
        <div className="flex items-center justify-between gap-3">
          <figcaption className="text-muted-foreground text-[13px]">Example</figcaption>
          <p className="bg-secondary rounded-[14px] px-3.5 py-2.5 text-sm">
            How fast do I report a stolen laptop?
          </p>
        </div>
        <p className="text-sm leading-[1.55]">
          Report it to the Service Desk <strong>within one hour</strong> after you notice it, at{' '}
          <strong>any time of day or night</strong>.{' '}
          <span className="bg-secondary rounded-md px-1.5 py-px text-xs font-semibold">[1]</span>
        </p>
        <p className="flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-[13px]">
          <FileIcon width={20} height={24} />
          <span className="flex-1 font-semibold">security-policy.pdf</span>
          <span className="text-muted-foreground">p. 4</span>
        </p>
      </figure>

      <ul className="text-soft-foreground flex flex-col gap-3 text-[15px]">
        {PROMISES.map((promise) => (
          <li key={promise} className="flex items-center gap-2.5">
            <CheckIcon width={18} height={18} strokeWidth={2.2} className="text-foreground" />
            {promise}
          </li>
        ))}
      </ul>
    </div>
  )
}

const STEPS = [
  { title: 'Upload your files', text: 'PDF, PNG and JPG files, up to 20 MB each.' },
  {
    title: 'Ask in plain language',
    text: 'DocuMind searches every page and image for you.',
  },
  { title: 'Check the source', text: 'Every answer names the exact page or image.' },
]

export function RegisterPanel() {
  return (
    <div className="flex flex-col gap-7">
      <PanelTitle label="Get started in 3 steps">
        From upload to cited answer in seconds.
      </PanelTitle>
      <ol className="flex max-w-[480px] flex-col gap-3.5">
        {STEPS.map(({ title, text }, index) => (
          <li key={title} className="bg-card flex items-start gap-4 rounded-2xl border p-[18px]">
            <span
              aria-hidden="true"
              className="bg-primary text-primary-foreground flex size-9 shrink-0 items-center justify-center rounded-full font-bold"
            >
              {index + 1}
            </span>
            <div>
              <h3 className="font-semibold">{title}</h3>
              <p className="text-muted-foreground mt-1 text-sm leading-normal">{text}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
