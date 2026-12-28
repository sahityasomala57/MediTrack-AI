import { useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'
import {
  Eye,
  EyeOff,
  ShieldCheck,
  FileCheck2,
  BellRing,
  Bot,
  Copy,
  Check,
  FlaskConical,
  KeyRound,
  Terminal,
} from 'lucide-react'
import { AlertBanner, Badge, Button, Field, Logo } from '../components/ui'
import { LanguageSwitcher } from '../components/ui/LanguageSwitcher'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { getPasswordStrength, isValidEmail } from '../lib/utils'

const ENV_SNIPPET = `VITE_SUPABASE_URL=https://YOUR_PROJECT_ID.supabase.co
VITE_SUPABASE_PUBLISHABLE_KEY=YOUR_PUBLISHABLE_KEY
VITE_API_BASE_URL=http://localhost:8000
VITE_DEMO_MODE=false`

function AuthShell({ children }) {
  const { t } = useTranslation()
  return (
    <div className="grid min-h-screen bg-white lg:grid-cols-[1.08fr_1fr] dark:bg-slate-950">
      {/* Left healthcare hero panel */}
      <aside className="relative hidden overflow-hidden bg-gradient-to-br from-teal-900 via-teal-800 to-emerald-900 p-12 text-white lg:flex lg:flex-col lg:justify-between xl:p-16">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-24 -right-24 h-80 w-80 rounded-full bg-teal-400/15 blur-3xl"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -bottom-24 -left-24 h-80 w-80 rounded-full bg-emerald-400/15 blur-3xl"
        />
        <div className="relative z-10">
          <Logo size="lg" invert subtitle />
        </div>
        <div className="relative z-10 max-w-lg">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1 text-xs font-semibold text-teal-100 ring-1 ring-white/20">
            <ShieldCheck size={14} />
            {t('auth.heroBadge')}
          </span>
          <h1 className="mt-5 font-display text-4xl font-bold leading-tight tracking-tight xl:text-[42px]">
            {t('auth.heroTitle')}
          </h1>
          <p className="mt-4 text-base leading-relaxed text-teal-100/90">
            {t('auth.heroSubtitle')}
          </p>

          <ul className="mt-8 space-y-4 text-sm text-teal-50">
            {[
              [FileCheck2, t('auth.heroPoint1')],
              [BellRing, t('auth.heroPoint2')],
              [Bot, t('auth.heroPoint3')],
            ].map(([Icon, text]) => (
              <li key={text} className="flex items-start gap-3">
                <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/12 text-teal-200">
                  <Icon size={15} />
                </span>
                <span className="leading-relaxed">{text}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative z-10 text-xs text-teal-100/70">
          {t('auth.privacyNote')}
        </p>
      </aside>

      {/* Right form / setup panel */}
      <main className="flex flex-col justify-center px-6 py-10 sm:px-10">
        <div className="mx-auto w-full max-w-md">
          <div className="mb-6 flex items-center justify-between gap-2">
            <div className="lg:hidden">
              <Logo size="md" subtitle />
            </div>
            <div className="ml-auto">
              <LanguageSwitcher compact />
            </div>
          </div>
          {children}
        </div>
      </main>
    </div>
  )
}

function SetupRequiredPanel({ configStatus, onEnterDemo }) {
  const { t } = useTranslation()
  const [copied, setCopied] = useState(false)

  const copySnippet = async () => {
    try {
      await navigator.clipboard.writeText(ENV_SNIPPET)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard may be blocked in some contexts
    }
  }

  return (
    <div className="space-y-5 animate-fade-in">
      <div className="flex items-center gap-2">
        <Badge status="Unverified" dot>{t('auth.setupRequired')}</Badge>
        <Badge status="Manual">{t('auth.noAuthConnected')}</Badge>
      </div>
      <div>
        <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Connect Supabase Auth to enable login
        </h2>
        <p className="mt-1.5 text-sm leading-relaxed text-slate-600 dark:text-slate-400">
          Real login and registration are disabled until your Supabase project credentials are configured. MediTrack AI will never fake authentication.
        </p>
      </div>

      <AlertBanner variant="warning" title={t('auth.missingEnvVars')}>
        <ul className="mt-1 list-inside list-disc space-y-1 font-mono text-xs">
          {configStatus.missingSupabaseVars.map(v => (
            <li key={v}>{v}</li>
          ))}
        </ul>
      </AlertBanner>

      <div className="rounded-2xl border border-slate-200 bg-slate-950 p-4 text-slate-100 dark:border-slate-700">
        <div className="mb-2.5 flex items-center justify-between gap-2 text-xs text-slate-400">
          <span className="flex items-center gap-1.5 font-medium">
            <Terminal size={13} />
            frontend/.env.local
          </span>
          <button
            type="button"
            onClick={copySnippet}
            className="inline-flex items-center gap-1 rounded-md bg-slate-800 px-2 py-1 text-[11px] font-medium text-slate-200 transition hover:bg-slate-700"
          >
            {copied ? <Check size={12} className="text-emerald-400" /> : <Copy size={12} />}
            {copied ? t('assistant.copied') : t('auth.copyBtn')}
          </button>
        </div>
        <pre className="thin-scroll overflow-x-auto text-xs leading-relaxed text-teal-200">
          {ENV_SNIPPET}
        </pre>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4 text-xs leading-relaxed text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300">
        <p className="flex items-center gap-1.5 font-semibold text-slate-900 dark:text-white">
          <KeyRound size={14} className="text-teal-700 dark:text-teal-400" />
          Security &amp; setup steps
        </p>
        <ol className="mt-2 list-inside list-decimal space-y-1">
          <li>Copy <code className="rounded bg-white px-1 py-0.5 font-mono dark:bg-slate-800">frontend/.env.example</code> to <code className="rounded bg-white px-1 py-0.5 font-mono dark:bg-slate-800">.env.local</code> and add your Supabase URL + Publishable key.</li>
          <li>{t('auth.redirectUrlsHint')} <code className="font-mono">/auth/callback</code>, <code className="font-mono">/reset-password</code></li>
          <li>{t('auth.restartHint')} <code className="font-mono">npm run dev</code>.</li>
        </ol>
      </div>

      <div className="border-t border-slate-200 pt-5 dark:border-slate-800">
        <p className="mb-2.5 text-xs font-medium text-slate-500 dark:text-slate-400">
          Want to inspect the upgraded UI before configuring Supabase?
        </p>
        <Button variant="secondary" className="w-full" onClick={onEnterDemo}>
          <FlaskConical size={16} className="text-amber-600" />
          {t('auth.demoPreviewBtn')}
        </Button>
        <p className="mt-2 text-center text-[11px] text-slate-400 dark:text-slate-500">
          Does not sign you in, verify credentials, or connect to any database.
        </p>
      </div>
    </div>
  )
}

export default function Auth({ register = false }) {
  const {
    isAuthenticated,
    isLive,
    isDemo,
    isUnconfigured,
    configStatus,
    signIn,
    signUp,
    enterDemoMode,
    resendVerificationEmail,
  } = useAuth()
  const { notify } = useToast()
  const { t } = useTranslation()
  const navigate = useNavigate()
  const location = useLocation()

  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [showResend, setShowResend] = useState(false)
  const [fieldErrors, setFieldErrors] = useState({})

  const redirectTo = location.state?.from?.pathname || '/'

  if (isAuthenticated && (isLive || isDemo)) {
    return <Navigate to={redirectTo} replace />
  }

  const strength = register ? getPasswordStrength(password) : null

  const validate = () => {
    const errs = {}
    if (register && name.trim().length < 2) {
      errs.name = `${t('auth.fullNameLabel')} (${t('common.required')})`
    }
    if (!isValidEmail(email)) {
      errs.email = t('errors.invalidEmail')
    }
    if (password.length < (register ? 8 : 6)) {
      errs.password = register
        ? `${t('auth.passwordLabel')} (min 8)`
        : t('auth.passwordLabel')
    }
    if (register && password !== confirm) {
      errs.confirm = t('errors.passwordMismatch')
    }
    setFieldErrors(errs)
    return Object.keys(errs).length === 0
  }

  const handleSubmit = async e => {
    e.preventDefault()
    setError('')
    setShowResend(false)
    if (!validate()) return

    setSubmitting(true)
    try {
      if (register) {
        const result = await signUp({ name, email, password })
        if (result.needsEmailConfirmation) {
          notify({
            title: 'Verification email sent',
            message: 'Please check your inbox to confirm your email address.',
            type: 'success',
          })
          navigate('/verify-email', { state: { email: email.trim() } })
        } else {
          notify({ title: 'Account created', message: 'Welcome to MediTrack AI!', type: 'success' })
          navigate(redirectTo, { replace: true })
        }
      } else {
        await signIn({ email, password })
        notify({ title: 'Welcome back', message: 'Signed in successfully.', type: 'success' })
        navigate(redirectTo, { replace: true })
      }
    } catch (err) {
      setError(err.message)
      if (err.message.toLowerCase().includes('not verified')) {
        setShowResend(true)
      }
    } finally {
      setSubmitting(false)
    }
  }

  const handleResend = async () => {
    try {
      await resendVerificationEmail(email)
      notify({ title: 'Verification email resent', message: `Check ${email} for a fresh link.`, type: 'success' })
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <AuthShell>
      {isUnconfigured ? (
        <SetupRequiredPanel
          configStatus={configStatus}
          onEnterDemo={() => {
            enterDemoMode()
            navigate('/')
          }}
        />
      ) : (
        <div className="space-y-6 animate-fade-in">
          <div>
            <h2 className="font-display text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
              {register ? t('auth.registerTitle') : t('auth.loginTitle')}
            </h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              {register ? t('auth.registerSubtitle') : t('auth.loginSubtitle')}
            </p>
          </div>

          {register && (
            <div className="rounded-2xl border border-teal-200 bg-teal-50/70 p-3.5 text-xs text-teal-950 dark:border-teal-900 dark:bg-teal-950/40 dark:text-teal-100">
              <p className="font-bold">{t('auth.whyWeAskTitle')}</p>
              <p className="mt-1 leading-relaxed opacity-90">{t('auth.whyWeAskDesc')}</p>
            </div>
          )}

          {error && (
            <AlertBanner
              variant="error"
              action={
                showResend && isValidEmail(email) ? (
                  <Button size="sm" variant="secondary" onClick={handleResend}>
                    {t('auth.resendVerifyBtn')}
                  </Button>
                ) : null
              }
            >
              {error}
            </AlertBanner>
          )}

          <form onSubmit={handleSubmit} className="space-y-4" noValidate>
            {register && (
              <Field
                label={t('auth.fullNameLabel')}
                name="name"
                required
                autoComplete="name"
                placeholder={t('auth.fullNamePlaceholder')}
                value={name}
                error={fieldErrors.name}
                onChange={e => setName(e.target.value)}
              />
            )}
            <Field
              label={t('auth.emailLabel')}
              name="email"
              type="email"
              required
              autoComplete="email"
              placeholder={t('auth.emailPlaceholder')}
              value={email}
              error={fieldErrors.email}
              onChange={e => setEmail(e.target.value)}
            />
            <div>
              <Field
                label={t('auth.passwordLabel')}
                name="password"
                type={showPassword ? 'text' : 'password'}
                required
                autoComplete={register ? 'new-password' : 'current-password'}
                placeholder="••••••••"
                value={password}
                error={fieldErrors.password}
                onChange={e => setPassword(e.target.value)}
                rightSlot={
                  <button
                    type="button"
                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                    onClick={() => setShowPassword(s => !s)}
                    className="rounded-md p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                  >
                    {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                  </button>
                }
              />
              {register && password && (
                <div className="mt-2 space-y-1">
                  <div className="flex gap-1">
                    {[1, 2, 3, 4].map(bar => (
                      <div
                        key={bar}
                        className={`h-1 flex-1 rounded-full transition-colors ${
                          strength.score >= bar ? strength.color : 'bg-slate-200 dark:bg-slate-800'
                        }`}
                      />
                    ))}
                  </div>
                  <p className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                    {strength.label}
                  </p>
                </div>
              )}
            </div>

            {register && (
              <Field
                label={t('auth.confirmPasswordLabel')}
                name="confirm"
                type={showPassword ? 'text' : 'password'}
                required
                autoComplete="new-password"
                placeholder="••••••••"
                value={confirm}
                error={fieldErrors.confirm}
                onChange={e => setConfirm(e.target.value)}
              />
            )}

            {!register && (
              <div className="flex items-center justify-end">
                <Link
                  to="/forgot-password"
                  className="text-xs font-semibold text-teal-700 hover:text-teal-800 hover:underline dark:text-teal-400"
                >
                  {t('auth.forgotPasswordLink')}
                </Link>
              </div>
            )}

            <Button type="submit" loading={submitting} className="w-full" size="lg">
              {register ? t('auth.createAccountBtn') : t('auth.signInBtn')}
            </Button>
          </form>

          <div className="rounded-2xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900/50 dark:text-slate-300">
            <p className="font-semibold text-slate-900 dark:text-white">{t('auth.onboardingTitle')}</p>
            <ul className="mt-1.5 space-y-1">
              <li>{t('auth.onboardingStep1')}</li>
              <li>{t('auth.onboardingStep2')}</li>
              <li>{t('auth.onboardingStep3')}</li>
            </ul>
          </div>

          <p className="text-center text-sm text-slate-600 dark:text-slate-400">
            {register ? `${t('auth.haveAccountText')} ` : `${t('auth.noAccountText')} `}
            <Link
              to={register ? '/login' : '/register'}
              className="font-semibold text-teal-700 hover:underline dark:text-teal-400"
            >
              {register ? t('auth.signInLink') : t('auth.createAccountLink')}
            </Link>
          </p>
        </div>
      )}
    </AuthShell>
  )
}
