import { useAuth } from '@/features/auth/auth-context'
import { Header } from '@/layout/Header'
import { usePageTitle } from '@/lib/usePageTitle'

/** The page behind the login. Phase 5.2 replaces it with documents and chat. */
export function HomePage() {
  usePageTitle('Home')
  const auth = useAuth()
  if (auth.status !== 'signed_in') return null

  return (
    <div className="flex min-h-dvh flex-col">
      <Header user={auth.user} />
      <main className="bg-card mx-4 mb-4 flex-1 rounded-[20px] border px-7 py-5">
        <h1 className="text-[22px] font-semibold">You are logged in</h1>
        {auth.user.full_name && <p className="mt-2 break-words">{auth.user.full_name}</p>}
        <p className="text-muted-foreground mt-2 break-words">{auth.user.email}</p>
      </main>
    </div>
  )
}
