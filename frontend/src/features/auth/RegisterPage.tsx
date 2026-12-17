import { Link, useLocation, useNavigate } from 'react-router'
import { logIn, register, type Credentials } from '@/api/auth'
import { usePageTitle } from '@/lib/usePageTitle'
import { AuthForm } from './AuthForm.tsx'
import { AuthLayout } from './AuthLayout.tsx'
import { getLoginState, type LoginPageState } from './login-state.ts'
import { checkEmail, checkNewPassword, MIN_PASSWORD_LENGTH } from './validation.ts'

export function RegisterPage() {
  usePageTitle('Create an account')
  const location = useLocation()
  const navigate = useNavigate()

  async function handleSubmit(credentials: Credentials): Promise<void> {
    await register(credentials)
    try {
      await logIn(credentials)
    } catch {
      // The account exists now, so a second attempt here could only fail.
      const state: LoginPageState = {
        ...getLoginState(location.state),
        registeredEmail: credentials.email,
      }
      await navigate('/login', { replace: true, state })
    }
  }

  return (
    <AuthLayout
      title="Create an account"
      footer={
        <>
          Already have an account?{' '}
          <Link to="/login" state={location.state} className="font-semibold underline">
            Log in
          </Link>
        </>
      }
    >
      <AuthForm
        submitLabel="Create account"
        pendingLabel="Creating account…"
        passwordHint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
        passwordKind="new-password"
        validate={({ email, password }) => ({
          email: checkEmail(email),
          password: checkNewPassword(password),
        })}
        onSubmit={handleSubmit}
      />
    </AuthLayout>
  )
}
