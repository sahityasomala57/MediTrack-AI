import { Loader2 } from 'lucide-react'
import { Logo } from './Logo'

export function Spinner({ size = 20, className = '' }) {
  return <Loader2 size={size} className={`animate-spin text-teal-700 dark:text-teal-400 ${className}`} />
}

export function FullScreenLoader({ label = 'Checking your session...' }) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-slate-50 px-4 dark:bg-slate-950">
      <Logo size="lg" />
      <div className="flex items-center gap-2.5 text-sm font-medium text-slate-600 dark:text-slate-300">
        <Spinner size={18} />
        <span>{label}</span>
      </div>
    </div>
  )
}

export function CardSkeleton({ lines = 3 }) {
  return (
    <div className="card space-y-3">
      <div className="skeleton h-4 w-1/3" />
      {Array.from({ length: lines }).map((_, idx) => (
        <div key={idx} className={`skeleton h-3.5 ${idx === lines - 1 ? 'w-2/3' : 'w-full'}`} />
      ))}
    </div>
  )
}
