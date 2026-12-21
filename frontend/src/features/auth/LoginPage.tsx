import { Link, useLocation } from 'react-router'
import { logIn } from '@/api/auth'
import { usePageTitle } from '@/lib/usePageTitle'
import { useAuth } from './auth-context.ts'
import { AuthForm } from './AuthForm.tsx'
import { AuthLayout } from './AuthLayout.tsx'
import { LoginPanel } from './AuthPanels.tsx'
import { PasswordField, TextField } from './FormFields.tsx'
import { GoogleSignIn } from './google/GoogleSignIn.tsx'
import { getLoginState } from './login-state.ts'
import { useAuthForm } from './useAuthForm.ts'
import { useAuthProviders } from './useAuthProviders.ts'
import { checkEmail } from './validation.ts'

export function LoginPage() {
  usePageTitle('Log in')
  const auth = useAuth()
  const location = useLocation()
  const { registeredEmail } = getLoginState(location.state)
  const isClosed = useAuthProviders()?.registration === false

  let notice: string | undefined
  if (registeredEmail) notice = 'Your account is ready. Please log in.'
  else if (auth.status === 'signed_out' && auth.expired)
    notice = 'Your session has ended. Please log in again.'

  const { formProps, getFieldProps } = useAuthForm({
    initialValues: { email: registeredEmail ?? '', password: '' },
    validate: ({ email, password }) => ({
      email: checkEmail(email.trim()),
      password: password ? undefined : 'Enter your password.',
    }),
    onSubmit: ({ email, password }) => logIn({ email: email.trim(), password }),
  })

  return (
    <AuthLayout panel={<LoginPanel />}>
      <AuthForm
        {...formProps}
        title="Welcome back"
        subtitle="Log in to chat with your documents."
        notice={notice}
        submitLabel="Log in"
        pendingLabel="Logging in…"
        className="max-w-[400px] gap-[18px]"
        alternative={<GoogleSignIn />}
        footer={
          isClosed ? (
            // The owner makes the accounts here, so a link to the form would lead nowhere.
            'New accounts cannot be made on this server.'
          ) : (
            <>
              New to DocuMind?{' '}
              <Link
                to="/register"
                state={location.state}
                className="text-foreground font-semibold underline"
              >
                Create an account
              </Link>
            </>
          )
        }
      >
        <TextField
          {...getFieldProps('email')}
          type="email"
          label="Email"
          placeholder="you@company.com"
          autoComplete="username"
        />
        <PasswordField
          {...getFieldProps('password')}
          label="Password"
          placeholder="Enter your password"
          autoComplete="current-password"
        />
      </AuthForm>
    </AuthLayout>
  )
}
