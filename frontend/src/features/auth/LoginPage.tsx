import { Link, useLocation } from 'react-router'
import { logIn } from '@/api/auth'
import { Alert } from '@/components/ui/alert'
import { usePageTitle } from '@/lib/usePageTitle'
import { useAuth } from './auth-context.ts'
import { AuthForm } from './AuthForm.tsx'
import { AuthLayout } from './AuthLayout.tsx'
import { getLoginState } from './login-state.ts'
import { checkEmail } from './validation.ts'

export function LoginPage() {
  usePageTitle('Log in')
  const auth = useAuth()
  const location = useLocation()
  const { registeredEmail } = getLoginState(location.state)
  const hasExpired = auth.status === 'signed_out' && auth.expired

  return (
    <AuthLayout
      title="Log in"
      footer={
        <>
          No account yet?{' '}
          <Link to="/register" state={location.state} className="font-semibold underline">
            Create an account
          </Link>
        </>
      }
    >
      {registeredEmail ? (
        <Alert kind="info">Your account is ready. Please log in.</Alert>
      ) : (
        hasExpired && <Alert kind="info">Your session has ended. Please log in again.</Alert>
      )}
      <AuthForm
        submitLabel="Log in"
        pendingLabel="Logging in…"
        initialEmail={registeredEmail}
        passwordKind="current-password"
        validate={({ email, password }) => ({
          email: checkEmail(email),
          password: password ? undefined : 'Enter your password.',
        })}
        onSubmit={logIn}
      />
    </AuthLayout>
  )
}
