import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { MailCheck, RefreshCw, ArrowLeft } from 'lucide-react'
import { AlertBanner, Button, Card, Field, Logo } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { LanguageSwitcher } from '../components/ui/LanguageSwitcher'
import { isValidEmail } from '../lib/utils'

export default function VerifyEmail() {
  const { resendVerificationEmail, isLive, signOut, isAuthenticated } = useAuth()
  const { notify } = useToast()
  const { t } = useTranslation()
  const location = useLocation()
  const initialEmail = location.state?.email || ''

  const [email, setEmail] = useState(initialEmail)
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(false)
  const [error, setError] = useState('')

  const handleResend = async e => {
    e.preventDefault()
    setError('')
    setSent(false)
    if (!isValidEmail(email)) {
      setError('Enter the email address you registered with.')
      return
    }
    setSending(true)
    try {
      await resendVerificationEmail(email)
      setSent(true)
      notify({ title: 'Verification link sent', message: `Please check ${email}.`, type: 'success' })
    } catch (err) {
      setError(err.message)
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10 dark:bg-slate-950">
      <div className="mb-6 flex w-full max-w-md items-center justify-between">
        <Logo size="lg" subtitle />
        <LanguageSwitcher compact />
      </div>
      <Card className="w-full max-w-md space-y-5 p-6 sm:p-8 animate-fade-in">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300">
          <MailCheck size={24} />
        </div>
        <div className="text-center">
          <h1 className="font-display text-2xl font-bold text-slate-900 dark:text-white">
            {t('auth.verifyTitle')}
          </h1>
          <p className="mt-2 text-sm leading-relaxed text-slate-600 dark:text-slate-400">
            {t('auth.verifySubtitle', { email: email || t('auth.emailPlaceholder') })}
          </p>
        </div>

        {!isLive && (
          <AlertBanner variant="warning" title={t('auth.verifyEmailUnavailable')}>
            {t('auth.verifyEmailUnavailable')}
          </AlertBanner>
        )}

        {sent && (
          <AlertBanner variant="success">
            A new verification email has been sent. Please check your inbox and spam folder.
          </AlertBanner>
        )}
        {error && <AlertBanner variant="error">{error}</AlertBanner>}

        <form onSubmit={handleResend} className="space-y-3">
          {!initialEmail && (
            <Field
              label={t('auth.emailAddress')}
              type="email"
              required
              placeholder={t('auth.emailPlaceholder')}
              value={email}
              onChange={e => setEmail(e.target.value)}
            />
          )}
          <Button type="submit" variant="secondary" loading={sending} disabled={!isLive} className="w-full">
            <RefreshCw size={15} />
            {t('auth.resendVerifyBtn')}
          </Button>
        </form>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-4 text-sm dark:border-slate-800">
          <Link to="/login" className="inline-flex items-center gap-1.5 font-medium text-teal-700 hover:underline dark:text-teal-400">
            <ArrowLeft size={15} />
            {t('auth.backToLogin')}
          </Link>
          {isAuthenticated && (
            <button
              type="button"
              onClick={() => signOut()}
              className="text-xs font-medium text-slate-500 hover:text-rose-600"
            >
              Sign out
            </button>
          )}
        </div>
      </Card>
    </div>
  )
}
