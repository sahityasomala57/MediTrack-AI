import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { CheckCircle2, Eye, EyeOff } from 'lucide-react'
import { AlertBanner, Button, Card, Field, Logo } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useTranslation } from '../i18n/I18nContext'
import { LanguageSwitcher } from '../components/ui/LanguageSwitcher'
import { getPasswordStrength } from '../lib/utils'

export default function ResetPassword() {
  const { updatePassword, isLive, session, isRecoverySession } = useAuth()
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [show, setShow] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState(false)

  const strength = getPasswordStrength(password)
  const canReset = isLive && (Boolean(session) || isRecoverySession)

  const handleSubmit = async e => {
    e.preventDefault()
    setError('')
    if (password.length < 8) {
      setError('Password must be at least 8 characters long.')
      return
    }
    if (password !== confirm) {
      setError(t('errors.passwordMismatch'))
      return
    }
    setLoading(true)
    try {
      await updatePassword(password)
      setDone(true)
      setTimeout(() => navigate('/login'), 1800)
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
        {done ? (
          <div className="space-y-4 text-center">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-300">
              <CheckCircle2 size={24} />
            </div>
            <h1 className="font-display text-xl font-bold text-slate-900 dark:text-white">
              Password updated
            </h1>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Your password has been updated securely. Redirecting you to login...
            </p>
            <Link to="/login" className="btn w-full">
              Go to login
            </Link>
          </div>
        ) : (
          <>
            <div>
              <h1 className="font-display text-2xl font-bold text-slate-900 dark:text-white">
                {t('auth.resetPasswordTitle')}
              </h1>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                Choose a strong password to finish recovering your account.
              </p>
            </div>

            {!canReset && (
              <AlertBanner variant="warning" title={t('auth.resetLinkRequired')}>
                Open this page from the password-reset email sent to your inbox.{' '}
                <Link to="/forgot-password" className="font-semibold underline">
                  {t('auth.forgotBtn')}
                </Link>
              </AlertBanner>
            )}

            {error && <AlertBanner variant="error">{error}</AlertBanner>}

            <form onSubmit={handleSubmit} className="space-y-4" noValidate>
              <div>
                <Field
                  label={t('auth.newPassword')}
                  type={show ? 'text' : 'password'}
                  required
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  placeholder={t('auth.min8Chars')}
                  rightSlot={
                    <button
                      type="button"
                      aria-label={show ? 'Hide password' : 'Show password'}
                      onClick={() => setShow(s => !s)}
                      className="rounded-md p-1 text-slate-400 hover:text-slate-700"
                    >
                      {show ? <EyeOff size={16} /> : <Eye size={16} />}
                    </button>
                  }
                />
                {password && (
                  <p className="mt-1 text-[11px] text-slate-500">
                    Strength: <span className="font-semibold">{strength.label}</span>
                  </p>
                )}
              </div>
              <Field
                label={t('auth.confirmNewPassword')}
                type={show ? 'text' : 'password'}
                required
                value={confirm}
                onChange={e => setConfirm(e.target.value)}
                placeholder={t('auth.reenterPassword')}
              />
              <Button type="submit" loading={loading} disabled={!canReset} className="w-full" size="lg">
                {t('auth.resetPasswordBtn')}
              </Button>
            </form>
          </>
        )}
      </Card>
    </div>
  )
}
