import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react'
import { CheckCircle2, AlertCircle, Info, AlertTriangle, X } from 'lucide-react'
import { createId } from '../lib/utils'
import { LANGUAGE_STORAGE_KEY, normalizeLangCode } from '../i18n/languages'
import en from '../i18n/locales/en'
import hi from '../i18n/locales/hi'
import te from '../i18n/locales/te'
import ta from '../i18n/locales/ta'
import kn from '../i18n/locales/kn'
import ml from '../i18n/locales/ml'
import mr from '../i18n/locales/mr'
import bn from '../i18n/locales/bn'
import gu from '../i18n/locales/gu'

const TOAST_CATALOGS = { en, hi, te, ta, kn, ml, mr, bn, gu }

const ToastContext = createContext(null)

const ICONS = {
  success: CheckCircle2,
  error: AlertCircle,
  warning: AlertTriangle,
  info: Info,
}

const STYLES = {
  success: 'border-emerald-200 bg-white text-slate-900 dark:border-emerald-800 dark:bg-slate-900 dark:text-slate-100',
  error: 'border-rose-200 bg-white text-slate-900 dark:border-rose-800 dark:bg-slate-900 dark:text-slate-100',
  warning: 'border-amber-200 bg-white text-slate-900 dark:border-amber-800 dark:bg-slate-900 dark:text-slate-100',
  info: 'border-sky-200 bg-white text-slate-900 dark:border-sky-800 dark:bg-slate-900 dark:text-slate-100',
}

const ICON_TONES = {
  success: 'text-emerald-600 dark:text-emerald-400',
  error: 'text-rose-600 dark:text-rose-400',
  warning: 'text-amber-600 dark:text-amber-400',
  info: 'text-sky-600 dark:text-sky-400',
}

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])
  const timersRef = useRef({})

  const dismiss = useCallback(id => {
    clearTimeout(timersRef.current[id])
    delete timersRef.current[id]
    setToasts(prev => prev.filter(t => t.id !== id))
  }, [])

  const notify = useCallback(
    ({ title, message, type = 'info', duration = 4200, action }) => {
      const id = createId('toast')
      setToasts(prev => [...prev.slice(-3), { id, title, message, type, action }])
      if (duration > 0) {
        timersRef.current[id] = setTimeout(() => dismiss(id), duration)
      }
      return id
    },
    [dismiss]
  )

  const value = useMemo(() => ({ notify, dismiss }), [notify, dismiss])

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        aria-live="polite"
        className="no-print pointer-events-none fixed right-4 bottom-4 z-[60] flex w-[calc(100%-2rem)] max-w-sm flex-col gap-2.5"
      >
        {toasts.map(toast => {
          const Icon = ICONS[toast.type] || Info
          return (
            <div
              key={toast.id}
              role={toast.type === 'error' ? 'alert' : 'status'}
              className={`pointer-events-auto flex items-start gap-3 rounded-2xl border p-3.5 shadow-lg animate-fade-in ${STYLES[toast.type] || STYLES.info}`}
            >
              <Icon size={18} className={`mt-0.5 shrink-0 ${ICON_TONES[toast.type] || ICON_TONES.info}`} />
              <div className="min-w-0 flex-1">
                {toast.title && <p className="text-sm font-semibold">{toast.title}</p>}
                {toast.message && <p className="mt-0.5 text-xs text-slate-600 dark:text-slate-300">{toast.message}</p>}
                {toast.action && (
                  <button
                    type="button"
                    onClick={() => {
                      toast.action.onClick()
                      dismiss(toast.id)
                    }}
                    className="mt-2 text-xs font-semibold text-teal-700 underline underline-offset-2 hover:text-teal-800 dark:text-teal-400"
                  >
                    {toast.action.label}
                  </button>
                )}
              </div>
              <button
                type="button"
                aria-label={
                  TOAST_CATALOGS[
                    normalizeLangCode(
                      typeof window !== 'undefined' ? localStorage.getItem(LANGUAGE_STORAGE_KEY) : 'en'
                    )
                  ]?.common?.dismissNotification || en.common.dismissNotification
                }
                onClick={() => dismiss(toast.id)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800"
              >
                <X size={14} />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  const ctx = useContext(ToastContext)
  if (!ctx) throw new Error('useToast must be used within ToastProvider')
  return ctx
}
