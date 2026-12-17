import { Outlet } from 'react-router'
import { useAuth } from '@/features/auth/auth-context'
import { ChatProvider } from '@/features/chat/ChatProvider'
import { UploadProvider } from '@/features/documents/UploadProvider'
import { Header } from './Header.tsx'
import { Sidebar } from './Sidebar.tsx'

/** Everything around the pages of a logged-in user. */
export function AppLayout() {
  const auth = useAuth()
  if (auth.status !== 'signed_in') return null

  return (
    <UploadProvider>
      <ChatProvider>
        {/* From 768 px, the sidebar and the page scroll on their own. Below, the whole page does. */}
        <div className="flex min-h-dvh flex-col md:h-dvh">
          <Header user={auth.user} />
          <div className="flex min-h-0 flex-1 gap-4 px-4 pb-4">
            <div className="hidden w-[299px] shrink-0 overflow-y-auto md:block">
              <Sidebar />
            </div>
            <Outlet />
          </div>
        </div>
      </ChatProvider>
    </UploadProvider>
  )
}
