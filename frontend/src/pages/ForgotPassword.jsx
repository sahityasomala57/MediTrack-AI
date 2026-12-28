import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, MailCheck } from 'lucide-react'
import { AlertBanner, Button, Card, Field, Logo } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useTranslation } from '../i18n/I18nContext'
import { LanguageSwitcher } from '../components/ui/LanguageSwitcher'
import { isValidEmail } from '../lib/utils'

export default function ForgotPassword() {
  const { requestPasswordReset, isLive } = useAuth()
  const { t } = useTranslation()
  const [email, setEmail] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)

  const handleSubmit = async e => {
    e.preventDefault()
    setError('')
    if (!isValidEmail(email)) {
      setError(t('errors.invalidEmail'))
      return
    }
    setLoading(true)
    try {
      await requestPasswordReset(email)
      setSent(true)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10 dark:bg-slate-950">
      <div className="mb-6 flex w-full max-w-md items-center justify-between">
        <Logo size="lg" subtitle />
        <LanguageSwitcher compact />
      </div>
      <Card className="w-full max-w-md space-y-5 p-6 sm:p-8 animate-fade-in">
        {sent ? (
          <div className="space-y-4 text-center">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-300">
              <MailCheck size={24} />
            </div>
            <h1 className="font-display text-xl font-bold text-slate-900 dark:text-white">
              {t('auth.checkInboxTitle')}
            </h1>
            <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-400">
              {t('auth.checkInboxDesc', { email })}
            </p>
            <Link to="/login" className="btn w-full">
              {t('auth.backToLogin')}
            </Link>
          </div>
        ) : (
          <>
            <div>
              <h1 className="font-display text-2xl font-bold text-slate-900 dark:text-white">
                {t('auth.forgotTitle')}
              </h1>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                {t('auth.forgotSubtitle')}
              </p>
            </div>

            {!isLive && (
              <AlertBanner variant="warning" title={t('auth.forgotTitle')}>
                {t('auth.forgotSubtitle')}
              </AlertBanner>
            )}

            {error && <AlertBanner variant="error">{error}</AlertBanner>}

            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <Field
                label={t('auth.emailLabel')}
                type="email"
                required
                placeholder={t('auth.emailPlaceholder')}
                value={email}
                onChange={e => setEmail(e.target.value)}
              />
              <Button type="submit" loading={loading} disabled={!isLive} className="w-full" size="lg">
                {t('auth.sendResetBtn')}
              </Button>
            </form>

            <Link
              to="/login"
              className="inline-flex items-center gap-1.5 text-sm font-medium text-teal-700 hover:underline dark:text-teal-400"
            >
              <ArrowLeft size={15} />
              Back to login
            </Link>
          </>
        )}
      </Card>
    </div>
  )
}
