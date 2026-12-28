import { getInitials } from '../../lib/utils'

const SIZES = {
  sm: 'h-8 w-8 text-xs',
  md: 'h-10 w-10 text-sm',
  lg: 'h-14 w-14 text-lg',
  xl: 'h-20 w-20 text-2xl',
}

export function Avatar({ name, src, size = 'md', className = '' }) {
  const sizeClass = SIZES[size] || SIZES.md
  if (src) {
    return (
      <img
        src={src}
        alt={name || 'User avatar'}
        className={`shrink-0 rounded-full object-cover ring-2 ring-white shadow-sm dark:ring-slate-800 ${sizeClass} ${className}`}
      />
    )
  }
  return (
    <div
      aria-label={name || 'User avatar'}
      className={`flex shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-teal-600 to-emerald-600 font-display font-bold text-white ring-2 ring-white shadow-sm dark:ring-slate-800 ${sizeClass} ${className}`}
    >
      {getInitials(name)}
    </div>
  )
}
