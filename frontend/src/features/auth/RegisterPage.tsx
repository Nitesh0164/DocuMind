import { Link, Navigate, useLocation, useNavigate } from 'react-router'
import { logIn, register } from '@/api/auth'
import { usePageTitle } from '@/lib/usePageTitle'
import { AuthForm } from './AuthForm.tsx'
import { AuthLayout } from './AuthLayout.tsx'
import { RegisterPanel } from './AuthPanels.tsx'
import { PasswordField, TextField } from './FormFields.tsx'
import { GoogleSignIn } from './google/GoogleSignIn.tsx'
import { getLoginState, type LoginPageState } from './login-state.ts'
import { PasswordStrengthMeter } from './PasswordStrengthMeter.tsx'
import { useAuthForm } from './useAuthForm.ts'
import { useAuthProviders } from './useAuthProviders.ts'
import {
  checkConfirmation,
  checkEmail,
  checkName,
  checkNewPassword,
  MIN_PASSWORD_LENGTH,
} from './validation.ts'

export function RegisterPage() {
  usePageTitle('Create an account')
  const location = useLocation()
  const navigate = useNavigate()
  const isClosed = useAuthProviders()?.registration === false

  const { formProps, getFieldProps, values } = useAuthForm({
    initialValues: { fullName: '', email: '', password: '', confirmation: '' },
    validate: ({ fullName, email, password, confirmation }) => ({
      fullName: checkName(fullName.trim()),
      email: checkEmail(email.trim()),
      password: checkNewPassword(password),
      confirmation: checkConfirmation(password, confirmation),
    }),
    onSubmit: async ({ fullName, email, password }) => {
      const credentials = { email: email.trim(), password }
      await register({ ...credentials, full_name: fullName.trim() })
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
    },
  })

  // A server on which only the owner makes accounts. The form would end in an error, and
  // the server refuses it anyway: this only saves the visitor from filling it in.
  if (isClosed) return <Navigate to="/login" replace state={location.state} />

  return (
    <AuthLayout panel={<RegisterPanel />}>
      <AuthForm
        {...formProps}
        title="Create your account"
        subtitle="Upload your first document in under a minute."
        submitLabel="Create account"
        pendingLabel="Creating account…"
        className="max-w-[420px] gap-4"
        alternative={<GoogleSignIn />}
        footer={
          <>
            Already have an account?{' '}
            <Link
              to="/login"
              state={location.state}
              className="text-foreground font-semibold underline"
            >
              Log in
            </Link>
          </>
        }
      >
        <TextField
          {...getFieldProps('fullName')}
          label="Full name"
          placeholder="Your name"
          autoComplete="name"
        />
        <TextField
          {...getFieldProps('email')}
          type="email"
          label="Work email"
          placeholder="you@company.com"
          autoComplete="username"
        />
        <PasswordField
          {...getFieldProps('password')}
          label="Password"
          placeholder={`At least ${MIN_PASSWORD_LENGTH} characters`}
          autoComplete="new-password"
          hint={`Use ${MIN_PASSWORD_LENGTH}+ characters. Longer is stronger, and so are numbers and symbols.`}
        >
          <PasswordStrengthMeter
            password={values.password}
            personal={[values.fullName, values.email]}
          />
        </PasswordField>
        <TextField
          {...getFieldProps('confirmation')}
          type="password"
          label="Confirm password"
          placeholder="Re-enter your password"
          autoComplete="new-password"
        />
      </AuthForm>
    </AuthLayout>
  )
}
