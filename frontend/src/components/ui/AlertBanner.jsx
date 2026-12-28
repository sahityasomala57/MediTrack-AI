import { Info, AlertTriangle, CheckCircle2, AlertCircle, ShieldAlert } from 'lucide-react'

const STYLES = {
  info: {
    box: 'border-sky-200 bg-sky-50/80 text-sky-900 dark:border-sky-900 dark:bg-sky-950/40 dark:text-sky-100',
    icon: Info,
    iconColor: 'text-sky-600 dark:text-sky-400',
  },
  warning: {
    box: 'border-amber-200 bg-amber-50/90 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100',
    icon: AlertTriangle,
    iconColor: 'text-amber-600 dark:text-amber-400',
  },
  success: {
    box: 'border-emerald-200 bg-emerald-50/90 text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100',
    icon: CheckCircle2,
    iconColor: 'text-emerald-600 dark:text-emerald-400',
  },
  error: {
    box: 'border-rose-200 bg-rose-50/90 text-rose-950 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100',
    icon: AlertCircle,
    iconColor: 'text-rose-600 dark:text-rose-400',
  },
  safety: {
    box: 'border-teal-200 bg-teal-50/70 text-teal-950 dark:border-teal-900 dark:bg-teal-950/40 dark:text-teal-100',
    icon: ShieldAlert,
    iconColor: 'text-teal-700 dark:text-teal-400',
  },
}

export function AlertBanner({ variant = 'info', title, children, action, className = '' }) {
  const cfg = STYLES[variant] || STYLES.info
  const Icon = cfg.icon
  return (
    <div
      role={variant === 'error' ? 'alert' : 'status'}
      className={`flex gap-3 rounded-2xl border p-4 text-sm ${cfg.box} ${className}`}
    >
      <Icon size={18} className={`mt-0.5 shrink-0 ${cfg.iconColor}`} />
      <div className="min-w-0 flex-1">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className={title ? 'mt-1 text-xs leading-relaxed opacity-90 sm:text-sm' : 'text-xs leading-relaxed sm:text-sm'}>{children}</div>}
        {action && <div className="mt-3">{action}</div>}
      </div>
    </div>
  )
}
