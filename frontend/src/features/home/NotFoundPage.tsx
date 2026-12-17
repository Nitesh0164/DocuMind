import { Link } from 'react-router'
import { FullPageStatus } from '@/components/FullPageStatus'
import { usePageTitle } from '@/lib/usePageTitle'

export function NotFoundPage() {
  usePageTitle('Page not found')
  return (
    <FullPageStatus>
      <h1 className="text-[22px] font-semibold">This page does not exist</h1>
      <Link to="/" className="font-semibold underline">
        Go to the start page
      </Link>
    </FullPageStatus>
  )
}
