import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AlertBanner, Card, Logo, Spinner } from '../components/ui'
import { supabase } from '../lib/supabase'
import { useTranslation } from '../i18n/I18nContext'

export default function AuthCallback() {
  const { t } = useTranslation()
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true

    async function handleCallback() {
      if (!supabase) {
        if (active) setError('Supabase Auth is not configured in this environment.')
        return
      }

      const errorDesc = searchParams.get('error_description')
      if (errorDesc) {
        if (active) setError(decodeURIComponent(errorDesc.replace(/\+/g, ' ')))
        return
      }

      const code = searchParams.get('code')
      const next = searchParams.get('next') || '/'

      if (code) {
        const { error: exchangeError } = await supabase.auth.exchangeCodeForSession(code)
        if (exchangeError) {
          if (active) setError(exchangeError.message)
          return
        }
        if (active) navigate(next, { replace: true })
        return
      }

      // Hash-fragment / already-handled session fallback
      const { data } = await supabase.auth.getSession()
      if (data?.session) {
        if (active) navigate(next, { replace: true })
      } else if (active) {
        setError('This verification or sign-in link is invalid or has expired.')
      }
    }

    handleCallback()
    return () => {
      active = false
    }
  }, [searchParams, navigate])

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-10 dark:bg-slate-950">
      <div className="mb-6">
        <Logo size="lg" subtitle />
      </div>
      <Card className="w-full max-w-md p-6 text-center sm:p-8">
        {error ? (
          <div className="space-y-4">
            <AlertBanner variant="error" title={t('auth.verifyCallbackError')}>
              {error}
            </AlertBanner>
            <Link to="/login" className="btn w-full">
              {t('auth.backToLogin')}
            </Link>
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 py-4">
            <Spinner size={28} />
            <h1 className="font-display text-lg font-bold text-slate-900 dark:text-white">
              {t('common.loadingSession')}
            </h1>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Please wait while we verify your sign-in link.
            </p>
          </div>
        )}
      </Card>
    </div>
  )
}
