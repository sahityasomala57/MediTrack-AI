import { FlaskConical, LogOut } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'
import { useTranslation } from '../i18n/I18nContext'

export function DemoBanner() {
  const { isDemo, exitDemoMode } = useAuth()
  const { t } = useTranslation()
  const navigate = useNavigate()

  if (!isDemo) return null

  return (
    <div className="no-print border-b border-amber-200 bg-amber-50 px-4 py-2 text-amber-950 dark:border-amber-900/70 dark:bg-amber-950/50 dark:text-amber-100">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 font-medium">
          <FlaskConical size={14} className="shrink-0 text-amber-700 dark:text-amber-400" />
          <span>{t('common.demoBanner')}</span>
        </div>
        <button
          type="button"
          onClick={() => {
            exitDemoMode()
            navigate('/login')
          }}
          className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-white px-2.5 py-1 text-xs font-semibold text-amber-900 transition hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200 dark:hover:bg-amber-900"
        >
          <LogOut size={12} />
          {t('common.exitDemo')}
        </button>
      </div>
    </div>
  )
}
