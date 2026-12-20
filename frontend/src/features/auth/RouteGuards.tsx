import { Navigate, Outlet, useLocation } from 'react-router'
import { logOut } from '@/api/session'
import { FullPageStatus } from '@/components/FullPageStatus'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { useAuth } from './auth-context.ts'
import { getReturnPath, type LoginPageState } from './login-state.ts'

function Waiting() {
  const auth = useAuth()
  if (auth.status !== 'error') {
    return (
      <FullPageStatus>
        <p role="status" className="text-muted-foreground">
          Loading…
        </p>
      </FullPageStatus>
    )
  }
  return (
    <FullPageStatus>
      <Alert kind="error">{auth.message}</Alert>
      <div className="flex gap-3">
        <Button size="medium" onClick={auth.retry}>
          Try again
        </Button>
        <Button size="medium" variant="outline" onClick={logOut}>
          Log out
        </Button>
      </div>
    </FullPageStatus>
  )
}

/** Shows the pages inside only to logged-in users. The others go to the login page. */
export function ProtectedRoute() {
  const auth = useAuth()
  const location = useLocation()
  if (auth.status === 'signed_in') return <Outlet />
  if (auth.status !== 'signed_out') return <Waiting />

  const state: LoginPageState = { returnTo: location.pathname + location.search }
  return <Navigate to="/login" replace state={state} />
}

/**
 * Shows the pages inside only to admins. The others go to the start page.
 *
 * This only saves them a page full of errors. What protects the numbers is the server: it
 * answers every admin request of a normal user with 403.
 */
export function AdminRoute() {
  const auth = useAuth()
  if (auth.status === 'signed_in' && auth.user.role === 'admin') return <Outlet />
  return <Navigate to="/" replace />
}

/** Login and registration: pointless if you are logged in already. */
export function GuestRoute() {
  const auth = useAuth()
  const location = useLocation()
  if (auth.status === 'signed_out') return <Outlet />
  if (auth.status !== 'signed_in') return <Waiting />
  return <Navigate to={getReturnPath(location.state)} replace />
}
