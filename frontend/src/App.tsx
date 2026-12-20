import { Route, Routes } from 'react-router'
import { LoginPage } from '@/features/auth/LoginPage'
import { RegisterPage } from '@/features/auth/RegisterPage'
import { AdminPage } from '@/features/admin/AdminPage'
import { AdminRoute, GuestRoute, ProtectedRoute } from '@/features/auth/RouteGuards'
import { AllChatsPage } from '@/features/chat/AllChatsPage'
import { ChatPage } from '@/features/chat/ChatPage'
import { DocumentsPage } from '@/features/documents/DocumentsPage'
import { NotFoundPage } from '@/features/home/NotFoundPage'
import { AppLayout } from '@/layout/AppLayout'

function App() {
  return (
    <Routes>
      <Route element={<GuestRoute />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
      </Route>
      <Route element={<ProtectedRoute />}>
        <Route element={<AppLayout />}>
          <Route index element={<ChatPage />} />
          <Route path="/chats" element={<AllChatsPage />} />
          <Route path="/chats/:chatId" element={<ChatPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route element={<AdminRoute />}>
            <Route path="/admin" element={<AdminPage />} />
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}

export default App
