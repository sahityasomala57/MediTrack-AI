import { useTranslation } from '../../i18n/I18nContext'

const BADGE_STYLES = {
  Taken: 'bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/20 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-500/30',
  Active: 'bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/20 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-500/30',
  Verified: 'bg-teal-50 text-teal-700 ring-1 ring-inset ring-teal-600/20 dark:bg-teal-950/50 dark:text-teal-300 dark:ring-teal-500/30',
  confirmed: 'bg-teal-50 text-teal-700 ring-1 ring-inset ring-teal-600/20 dark:bg-teal-950/50 dark:text-teal-300 dark:ring-teal-500/30',
  processed: 'bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/20 dark:bg-sky-950/50 dark:text-sky-300 dark:ring-sky-500/30',
  reviewed: 'bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-600/20 dark:bg-indigo-950/50 dark:text-indigo-300 dark:ring-indigo-500/30',
  uploaded: 'bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-300',
  processing: 'bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-600/25 dark:bg-blue-950/50 dark:text-blue-300',
  Upcoming: 'bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/20 dark:bg-sky-950/50 dark:text-sky-300 dark:ring-sky-500/30',
  'Due now': 'bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-600/25 dark:bg-blue-950/50 dark:text-blue-300 dark:ring-blue-500/30',
  Scheduled: 'bg-sky-50 text-sky-700 ring-1 ring-inset ring-sky-600/20 dark:bg-sky-950/50 dark:text-sky-300',
  Missed: 'bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/20 dark:bg-rose-950/50 dark:text-rose-300 dark:ring-rose-500/30',
  failed: 'bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/20 dark:bg-rose-950/50 dark:text-rose-300 dark:ring-rose-500/30',
  Skipped: 'bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/25 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-500/30',
  Unverified: 'bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/25 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-500/30',
  unverified: 'bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/25 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-500/30',
  'Needs review': 'bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/25 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-500/30',
  needs_review: 'bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/25 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-500/30',
  Completed: 'bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-600/30',
  Discontinued: 'bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-400 dark:ring-slate-600/30',
  Archived: 'bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-400 dark:ring-slate-600/30',
  Prescription: 'bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-600/20 dark:bg-indigo-950/50 dark:text-indigo-300 dark:ring-indigo-500/30',
  prescription_extracted: 'bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-600/20 dark:bg-indigo-950/50 dark:text-indigo-300 dark:ring-indigo-500/30',
  Manual: 'bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-600/30',
  user_entered: 'bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-300 dark:ring-slate-600/30',
  Paused: 'bg-slate-100 text-slate-600 ring-1 ring-inset ring-slate-500/20 dark:bg-slate-800 dark:text-slate-400',
  'Low Stock': 'bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/20 dark:bg-rose-950/50 dark:text-rose-300',
  Demo: 'bg-amber-100 text-amber-900 ring-1 ring-inset ring-amber-600/30 dark:bg-amber-950/60 dark:text-amber-200 dark:ring-amber-500/40',
  Live: 'bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/25 dark:bg-emerald-950/50 dark:text-emerald-300 dark:ring-emerald-500/30',
}

const DOT_COLORS = {
  Taken: 'bg-emerald-500',
  Active: 'bg-emerald-500',
  Verified: 'bg-teal-500',
  confirmed: 'bg-teal-500',
  processed: 'bg-sky-500',
  Upcoming: 'bg-sky-500',
  Scheduled: 'bg-sky-500',
  'Due now': 'bg-blue-500 animate-pulse',
  Missed: 'bg-rose-500',
  failed: 'bg-rose-500',
  Skipped: 'bg-amber-500',
  Unverified: 'bg-amber-500',
  unverified: 'bg-amber-500',
  'Needs review': 'bg-amber-500',
  needs_review: 'bg-amber-500',
  Live: 'bg-emerald-500',
  Demo: 'bg-amber-500',
}

export function Badge({ status, children, dot = false, className = '' }) {
  const { translateStatus } = useTranslation()
  const label = children ?? (translateStatus(status) || String(status || '').replace(/_/g, ' '))
  const style =
    BADGE_STYLES[status] ||
    'bg-slate-100 text-slate-700 ring-1 ring-inset ring-slate-400/20 dark:bg-slate-800 dark:text-slate-300'
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${style} ${className}`}>
      {dot && <span className={`h-1.5 w-1.5 rounded-full ${DOT_COLORS[status] || 'bg-slate-400'}`} />}
      {label}
    </span>
  )
}
