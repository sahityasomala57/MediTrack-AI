import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
  ResponsiveContainer,
  CartesianGrid,
  PieChart,
  Pie,
  Cell,
} from 'recharts'
import { useTheme } from '../../context/ThemeContext'
import { useTranslation } from '../../i18n/I18nContext'

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-xs shadow-lg dark:border-slate-700 dark:bg-slate-900">
      {label && <p className="mb-1.5 font-semibold text-slate-900 dark:text-white">{label}</p>}
      <div className="space-y-1">
        {payload.map(entry => (
          <div key={entry.name} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-slate-600 dark:text-slate-300">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: entry.color || entry.payload?.color }} />
              {entry.name}
            </span>
            <span className="font-bold tabular-nums text-slate-900 dark:text-white">{entry.value}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

export function AdherenceBarChart({ data, height = 260 }) {
  const { resolvedTheme } = useTheme()
  const { t } = useTranslation()
  const isDark = resolvedTheme === 'dark'
  const axisColor = isDark ? '#94a3b8' : '#64748b'
  const gridColor = isDark ? '#1e2d45' : '#e2e8f0'

  if (!data || data.length === 0) {
    return (
      <div className="flex h-[220px] items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-500 dark:bg-slate-900/40 dark:text-slate-400">
        {t('reports.emptyTitle')}
      </div>
    )
  }

  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} barGap={2} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke={gridColor} />
        <XAxis
          dataKey="day"
          tick={{ fill: axisColor, fontSize: 12 }}
          axisLine={false}
          tickLine={false}
        />
        <YAxis
          allowDecimals={false}
          tick={{ fill: axisColor, fontSize: 12 }}
          axisLine={false}
          tickLine={false}
        />
        <Tooltip content={<CustomTooltip />} cursor={{ fill: isDark ? 'rgba(148,163,184,0.08)' : 'rgba(15,118,110,0.05)' }} />
        <Legend iconType="circle" wrapperStyle={{ fontSize: 12, paddingTop: 10 }} />
        <Bar dataKey="Taken" name={t('status.Taken')} fill="#0f766e" radius={[5, 5, 0, 0]} maxBarSize={24} />
        <Bar dataKey="Skipped" name={t('status.Skipped')} fill="#f59e0b" radius={[5, 5, 0, 0]} maxBarSize={24} />
        <Bar dataKey="Missed" name={t('status.Missed')} fill="#f43f5e" radius={[5, 5, 0, 0]} maxBarSize={24} />
      </BarChart>
    </ResponsiveContainer>
  )
}

export function StatusDonutChart({ taken, skipped, missed, height = 220 }) {
  const { t } = useTranslation()
  const total = taken + skipped + missed
  if (total === 0) {
    return (
      <div className="flex h-[200px] items-center justify-center rounded-xl bg-slate-50 text-sm text-slate-500 dark:bg-slate-900/40 dark:text-slate-400">
        {t('reports.emptyTitle')}
      </div>
    )
  }

  const slices = [
    { name: t('status.Taken'), value: taken, color: '#0f766e' },
    { name: t('status.Skipped'), value: skipped, color: '#f59e0b' },
    { name: t('status.Missed'), value: missed, color: '#f43f5e' },
  ].filter(s => s.value > 0)

  const rate = Math.round((taken / total) * 100)

  return (
    <div className="relative" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={slices}
            dataKey="value"
            nameKey="name"
            innerRadius="62%"
            outerRadius="84%"
            paddingAngle={3}
            stroke="none"
          >
            {slices.map(slice => (
              <Cell key={slice.name} fill={slice.color} />
            ))}
          </Pie>
          <Tooltip content={<CustomTooltip />} />
        </PieChart>
      </ResponsiveContainer>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
        <span className="font-display text-3xl font-bold tabular-nums text-slate-900 dark:text-white">
          {rate}%
        </span>
        <span className="text-xs font-medium text-slate-500 dark:text-slate-400">
          Adherence
        </span>
      </div>
    </div>
  )
}
