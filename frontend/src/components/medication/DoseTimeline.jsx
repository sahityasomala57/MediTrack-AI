import { Check, SkipForward, RotateCcw, Clock, ShieldCheck, AlertCircle, Sunrise, Sun, Sunset, Moon, CheckCircle2 } from 'lucide-react'
import { Badge, Button, EmptyState } from '../ui'
import { useTranslation } from '../../i18n/I18nContext'
import { formatDate, formatTime12h, formatTimestamp } from '../../lib/utils'

const RAIL_COLORS = {
  Taken: 'bg-emerald-500 ring-emerald-100 dark:ring-emerald-950',
  Missed: 'bg-rose-500 ring-rose-100 dark:ring-rose-950',
  Skipped: 'bg-amber-500 ring-amber-100 dark:ring-amber-950',
  'Due now': 'bg-blue-500 ring-blue-100 dark:ring-blue-950 animate-pulse',
  Scheduled: 'bg-sky-400 ring-sky-100 dark:ring-sky-950',
  Upcoming: 'bg-sky-400 ring-sky-100 dark:ring-sky-950',
}

const PERIOD_META = [
  { key: 'morning', label: 'Morning', icon: Sunrise, tone: 'text-amber-600 bg-amber-50 dark:bg-amber-950/50 dark:text-amber-300' },
  { key: 'afternoon', label: 'Afternoon', icon: Sun, tone: 'text-sky-600 bg-sky-50 dark:bg-sky-950/50 dark:text-sky-300' },
  { key: 'evening', label: 'Evening', icon: Sunset, tone: 'text-indigo-600 bg-indigo-50 dark:bg-indigo-950/50 dark:text-indigo-300' },
  { key: 'bedtime', label: 'Bedtime', icon: Moon, tone: 'text-violet-600 bg-violet-50 dark:bg-violet-950/50 dark:text-violet-300', optional: true },
]

function resolvePeriodKey(dose) {
  const sp = String(dose.slotPeriod || '').toLowerCase()
  if (sp === 'morning' || sp === 'afternoon' || sp === 'evening' || sp === 'bedtime') return sp
  const [hStr] = String(dose.time || '08:00').split(':')
  const hour = Number(hStr)
  if (Number.isNaN(hour) || hour < 12) return 'morning'
  if (hour < 17) return 'afternoon'
  if (hour < 21) return 'evening'
  return 'bedtime'
}

export function DoseTimeline({
  doses,
  completedTreatments = [],
  onAction,
  compact = false,
  isLive = false,
  emptyTitle,
  emptyDescription,
  emptyAction,
}) {
  const { t } = useTranslation()
  const resolvedEmptyTitle = emptyTitle || t('reminders.emptyTitle')
  const resolvedEmptyDesc = emptyDescription || t('reminders.emptyDesc')

  if ((!doses || doses.length === 0) && (!completedTreatments || completedTreatments.length === 0)) {
    return (
      <EmptyState
        icon={Clock}
        title={resolvedEmptyTitle}
        description={resolvedEmptyDesc}
        action={emptyAction}
      />
    )
  }

  const grouped = { morning: [], afternoon: [], evening: [], bedtime: [] }
  ;(doses || []).forEach(dose => {
    grouped[resolvePeriodKey(dose)].push(dose)
  })

  return (
    <div className="space-y-6">
      {(!doses || doses.length === 0) && (
        <EmptyState
          icon={Clock}
          title={resolvedEmptyTitle}
          description={resolvedEmptyDesc}
          action={emptyAction}
        />
      )}

      {PERIOD_META.map(period => {
        const list = grouped[period.key]
        if (period.optional && list.length === 0) return null
        if (compact && list.length === 0) return null
        if (!doses || doses.length === 0) return null
        const Icon = period.icon
        const periodLabel = t(`reminders.${period.key}`)
        return (
          <section key={period.key} className="space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className={`flex h-7 w-7 items-center justify-center rounded-lg ${period.tone}`}>
                  <Icon size={15} />
                </span>
                <h3 className="font-display text-sm font-bold text-slate-900 dark:text-white">
                  {periodLabel}
                </h3>
              </div>
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold tabular-nums text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                {t('reminders.doseCount', { count: list.length })}
              </span>
            </div>

            {list.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-200 px-4 py-3 text-xs text-slate-400 dark:border-slate-800">
                {t('reminders.noPeriodDoses', { period: periodLabel })}
              </div>
            ) : (
              <div className="relative space-y-2.5">
                {!compact && list.length > 1 && (
                  <div
                    aria-hidden="true"
                    className="absolute top-5 bottom-5 left-[4.85rem] hidden w-px bg-slate-200 sm:block dark:bg-slate-800"
                  />
                )}
                {list.map(dose => (
                  <div
                    key={dose.slotKey}
                    className={`group relative flex flex-col gap-3 rounded-2xl border p-4 transition-all sm:flex-row sm:items-center ${
                      dose.status === 'Due now'
                        ? 'border-blue-200 bg-blue-50/40 dark:border-blue-900 dark:bg-blue-950/20'
                        : dose.status === 'Missed'
                          ? 'border-rose-200/80 bg-rose-50/25 dark:border-rose-900/60 dark:bg-rose-950/15'
                          : 'border-slate-200 bg-white hover:border-teal-200 dark:border-slate-800 dark:bg-slate-900/60 dark:hover:border-teal-900'
                    }`}
                  >
                    <div className="flex items-center gap-3 sm:w-20 sm:shrink-0 sm:flex-col sm:items-end sm:gap-0.5 sm:pr-4">
                      <span className="font-display text-sm font-bold tabular-nums text-slate-900 dark:text-white">
                        {dose.time}
                      </span>
                      <span className="text-[11px] font-medium text-slate-500 dark:text-slate-400">
                        {formatTime12h(dose.time).split(' ')[1]}
                      </span>
                    </div>

                    {!compact && (
                      <span
                        aria-hidden="true"
                        className={`hidden h-3 w-3 shrink-0 rounded-full ring-4 sm:block ${RAIL_COLORS[dose.status] || RAIL_COLORS.Upcoming}`}
                      />
                    )}

                    <div className="min-w-0 flex-1 sm:pl-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="font-semibold text-slate-900 dark:text-white">{dose.name}</p>
                        {dose.dosage && (
                          <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                            {dose.dosage}
                          </span>
                        )}
                        {dose.dosePerAdmin && (
                          <span className="rounded-md bg-sky-50 px-2 py-0.5 text-xs font-medium text-sky-800 dark:bg-sky-950/60 dark:text-sky-200">
                            Dose: {dose.dosePerAdmin}
                          </span>
                        )}
                        {dose.verified ? (
                          <span title={t('doseTimeline.fromConfirmedRx')} className="inline-flex items-center text-teal-600 dark:text-teal-400">
                            <ShieldCheck size={14} />
                          </span>
                        ) : (
                          <span title={t('doseTimeline.userEnteredUnverified')} className="inline-flex items-center text-amber-600 dark:text-amber-400">
                            <AlertCircle size={14} />
                          </span>
                        )}
                      </div>
                      {(dose.foodInstructions || dose.additionalInstructions || dose.instructions || dose.actionAt || dose.autoMarkedMissed) && (
                        <p className="mt-1.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
                          {dose.foodInstructions && (
                            <span className="inline-flex items-center rounded-md bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-800 ring-1 ring-teal-200/70 dark:bg-teal-950/60 dark:text-teal-200 dark:ring-teal-800">
                              {dose.foodInstructions}
                            </span>
                          )}
                          {dose.additionalInstructions && (
                            <span className="inline-flex items-center rounded-md bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                              {dose.additionalInstructions}
                            </span>
                          )}
                          {dose.instructions && dose.instructions !== dose.foodInstructions && dose.instructions !== dose.additionalInstructions && (
                            <span>{dose.instructions}</span>
                          )}
                          {(dose.foodInstructions || dose.additionalInstructions || (dose.instructions && dose.instructions !== dose.foodInstructions)) &&
                          (dose.actionAt || dose.autoMarkedMissed)
                            ? ' · '
                            : ''}
                          {dose.autoMarkedMissed
                            ? 'Marked missed after grace period'
                            : dose.actionAt && (
                                <span className="font-medium text-slate-600 dark:text-slate-300">
                                  Recorded {dose.status.toLowerCase()} at {formatTimestamp(dose.actionAt)}
                                </span>
                              )}
                        </p>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2 sm:shrink-0 sm:justify-end">
                      <Badge status={dose.status} dot />
                      {onAction && (
                        <>
                          {dose.status !== 'Taken' && (
                            <Button size="sm" variant="emerald" onClick={() => onAction(dose.slotKey, 'Taken', dose)}>
                              <Check size={14} />
                              {t('reminders.markTaken')}
                            </Button>
                          )}
                          {dose.status !== 'Skipped' && (
                            <Button size="sm" variant="secondary" onClick={() => onAction(dose.slotKey, 'Skipped', dose)}>
                              <SkipForward size={14} />
                              {t('reminders.markSkipped')}
                            </Button>
                          )}
                          {!isLive && dose.hasExplicitLog && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => onAction(dose.slotKey, 'Undo', dose)}
                              title={t('reminders.undo')}
                            >
                              <RotateCcw size={14} />
                              {t('reminders.undo')}
                            </Button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        )
      })}

      {completedTreatments && completedTreatments.length > 0 && (
        <section className="space-y-2.5 border-t border-slate-100 pt-4 dark:border-slate-800">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                <CheckCircle2 size={15} />
              </span>
              <h3 className="font-display text-sm font-bold text-slate-900 dark:text-white">
                Completed Treatments
              </h3>
            </div>
            <span className="text-[11px] font-medium text-slate-500">
              Finished prescribed courses (not counted as missed)
            </span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {completedTreatments.map(item => (
              <div
                key={item.id}
                className="flex items-center justify-between gap-3 rounded-xl border border-emerald-200/70 bg-emerald-50/40 px-3.5 py-2.5 text-xs dark:border-emerald-900/60 dark:bg-emerald-950/20"
              >
                <div className="min-w-0">
                  <p className="truncate font-semibold text-slate-900 dark:text-white">
                    {item.name} {item.dosage}
                  </p>
                  <p className="text-slate-500 dark:text-slate-400">
                    {item.endDate ? `Completed on ${formatDate(item.endDate)}` : item.duration || 'Course completed'}
                  </p>
                </div>
                <Badge status="Completed">{t('doseTimeline.completedTreatment')}</Badge>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}
