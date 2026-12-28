import { Navigate, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { FullScreenLoader } from './ui'
import { useTranslation } from '../i18n/I18nContext'

export function ProtectedRoute({ children }) {
  const { t } = useTranslation()
  const { isAuthenticated, loading, isLive, profile } = useAuth()
  const location = useLocation()

  if (loading) {
    return <FullScreenLoader label={t('common.loadingSession')} />
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />
  }

  // In live Supabase mode, if email confirmation hasn't been completed, redirect to verification screen
  if (isLive && profile && !profile.emailVerified) {
    return <Navigate to="/verify-email" replace state={{ email: profile.email }} />
  }

  return children
}
