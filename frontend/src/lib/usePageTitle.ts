import { useEffect } from 'react'

/** The name in the browser tab. Screen readers also announce it. */
export function usePageTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} – DocuMind`
  }, [title])
}
