import { Activity } from 'lucide-react'

export function Logo({ size = 'md', subtitle = false, invert = false }) {
  const iconWrap = size === 'lg' ? 'h-11 w-11 rounded-2xl' : 'h-9 w-9 rounded-xl'
  const iconSize = size === 'lg' ? 22 : 18
  const titleSize = size === 'lg' ? 'text-xl' : 'text-base'

  return (
    <div className="flex items-center gap-2.5">
      <span
        className={`flex shrink-0 items-center justify-center shadow-sm ${iconWrap} ${
          invert
            ? 'bg-white/15 text-teal-100 ring-1 ring-white/25'
            : 'bg-gradient-to-br from-teal-600 to-emerald-600 text-white'
        }`}
      >
        <Activity size={iconSize} strokeWidth={2.4} />
      </span>
      <div className="leading-tight">
        <p className={`font-display font-bold tracking-tight ${titleSize} ${invert ? 'text-white' : 'text-slate-900 dark:text-white'}`}>
          MediTrack <span className={invert ? 'text-teal-200' : 'text-teal-700 dark:text-teal-400'}>AI</span>
        </p>
        {subtitle && (
          <p className={`text-[11px] font-medium ${invert ? 'text-teal-100/80' : 'text-slate-500 dark:text-slate-400'}`}>
            Smart Medication Care
          </p>
        )}
      </div>
    </div>
  )
}
