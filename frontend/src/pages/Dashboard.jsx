import { Link, useNavigate } from 'react-router-dom'
import {
  Pill,
  CheckCircle2,
  SkipForward,
  AlertCircle,
  FileUp,
  BellRing,
  Bot,
  BarChart3,
  Clock,
  ArrowRight,
  Plus,
  FileCheck2,
  Activity,
} from 'lucide-react'
import { Badge, Button, Card, CardSkeleton, EmptyState, PageHeader, StatCard } from '../components/ui'
import { DoseTimeline } from '../components/medication/DoseTimeline'
import { AdherenceBarChart } from '../components/medication/AdherenceChart'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { useTranslation } from '../i18n/I18nContext'
import { formatTime12h, formatTimestamp } from '../lib/utils'

const ACTIVITY_ICONS = {
  dose: CheckCircle2,
  medicine: Pill,
  prescription: FileCheck2,
}

export default function Dashboard() {
  const { profile, isDemo, isLive } = useAuth()
  const { t, getGreeting, formatDateLocale, formatNumberLocale } = useTranslation()
  const {
    activeMedicines,
    todayStr,
    todaySchedule,
    getCompletedTreatmentsForDate,
    weeklySeries,
    weeklyTotals,
    activity,
    setDoseStatus,
    dataLoading,
  } = useAppData()
  const navigate = useNavigate()

  const firstName = profile?.fullName?.trim().split(/\s+/)[0] || 'there'
  const takenToday = todaySchedule.filter(d => d.status === 'Taken').length
  const skippedToday = todaySchedule.filter(d => d.status === 'Skipped').length
  const missedToday = todaySchedule.filter(d => d.status === 'Missed').length
  const totalToday = todaySchedule.length
  const progressPct = totalToday > 0 ? Math.round((takenToday / totalToday) * 100) : 0

  const nextReminder =
    todaySchedule.find(d => d.status === 'Due now') ||
    todaySchedule.find(d => d.status === 'Upcoming')

  if (dataLoading) {
    return (
      <div className="space-y-6">
        <div className="skeleton h-10 w-64" />
        <div className="skeleton h-36 w-full rounded-2xl" />
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[1, 2, 3, 4].map(i => <CardSkeleton key={i} lines={2} />)}
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={`${getGreeting()}, ${firstName}`}
        subtitle={formatDateLocale(new Date(), {
          weekday: 'long',
          day: 'numeric',
          month: 'long',
          year: 'numeric',
        })}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
        actions={
          <>
            <Link to="/medicines" className="btn btn-light">
              <Plus size={16} />
              {t('dashboard.addMedicine')}
            </Link>
            <Link to="/upload" className="btn">
              <FileUp size={16} />
              {t('dashboard.uploadPrescription')}
            </Link>
          </>
        }
      />

      {activeMedicines.length === 0 && (
        <div className="rounded-2xl border border-teal-200 bg-teal-50/70 p-4 text-sm text-teal-950 dark:border-teal-900 dark:bg-teal-950/40 dark:text-teal-100">
          <p className="font-bold">{t('dashboard.gettingStartedTitle')}</p>
          <p className="mt-1 text-xs leading-relaxed opacity-90">{t('dashboard.gettingStartedDesc')}</p>
        </div>
      )}

      {/* Hero Next Reminder + Daily Progress Card */}
      <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-teal-800 via-teal-700 to-emerald-700 p-6 text-white shadow-lg shadow-teal-900/10 sm:p-7">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-16 -right-16 h-60 w-60 rounded-full bg-white/10 blur-2xl"
        />
        <div className="relative z-10 grid gap-6 lg:grid-cols-[1.4fr_1fr] lg:items-center">
          <div>
            <div className="flex flex-wrap items-center gap-2 text-xs font-semibold uppercase tracking-wider text-teal-100">
              <Clock size={14} />
              <span>{nextReminder?.status === 'Due now' ? t('dashboard.dueNow') : t('dashboard.nextReminder')}</span>
            </div>

            {nextReminder ? (
              <>
                <h2 className="mt-2 font-display text-2xl font-bold tracking-tight sm:text-3xl">
                  {nextReminder.name} <span className="font-medium text-teal-100">{nextReminder.dosage}</span>
                </h2>
                <p className="mt-1.5 text-sm text-teal-50/90">
                  {t('dashboard.scheduledAt', { time: `${nextReminder.time} (${formatTime12h(nextReminder.time)})` })}
                  {nextReminder.instructions ? ` · ${nextReminder.instructions}` : ''}
                </p>
                <div className="mt-5 flex flex-wrap gap-2.5">
                  <Button
                    variant="secondary"
                    className="!border-white/25 !bg-white !text-teal-900 hover:!bg-teal-50"
                    onClick={() => setDoseStatus(nextReminder.slotKey, 'Taken', nextReminder)}
                  >
                    <CheckCircle2 size={16} />
                    {t('dashboard.markTaken')}
                  </Button>
                  <Button
                    variant="ghost"
                    className="!border !border-white/25 !text-white hover:!bg-white/15"
                    onClick={() => setDoseStatus(nextReminder.slotKey, 'Skipped', nextReminder)}
                  >
                    <SkipForward size={16} />
                    {t('dashboard.markSkipped')}
                  </Button>
                </div>
              </>
            ) : (
              <>
                <h2 className="mt-2 font-display text-2xl font-bold tracking-tight sm:text-3xl">
                  {t('dashboard.noDosesTitle')}
                </h2>
                <p className="mt-1.5 text-sm text-teal-50/90">
                  {t('dashboard.noDosesDesc')}
                </p>
                <div className="mt-5">
                  <Link
                    to={totalToday === 0 ? '/upload' : '/reminders'}
                    className="inline-flex items-center gap-2 rounded-xl bg-white px-4 py-2.5 text-sm font-semibold text-teal-900 transition hover:bg-teal-50"
                  >
                    {totalToday === 0 ? t('dashboard.uploadPrescription') : t('dashboard.fullView')}
                    <ArrowRight size={15} />
                  </Link>
                </div>
              </>
            )}
          </div>

          {/* Today's progress widget */}
          <div className="rounded-2xl bg-white/12 p-5 ring-1 ring-white/20 backdrop-blur-xs">
            <div className="flex items-end justify-between gap-2">
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-teal-100">
                  {t('dashboard.todayProgress')}
                </p>
                <p className="mt-1 font-display text-3xl font-bold tabular-nums">
                  {formatNumberLocale(takenToday)}<span className="text-lg font-medium text-teal-200"> / {formatNumberLocale(totalToday)}</span>
                </p>
              </div>
              <span className="rounded-full bg-white/20 px-2.5 py-1 text-xs font-bold tabular-nums">
                {progressPct}%
              </span>
            </div>
            <div className="mt-3.5 h-2.5 w-full overflow-hidden rounded-full bg-black/20">
              <div
                className="h-full rounded-full bg-emerald-300 transition-all duration-500"
                style={{ width: `${progressPct}%` }}
              />
            </div>
            <div className="mt-3 flex flex-wrap justify-between gap-2 text-xs text-teal-100">
              <span>{t('dashboard.takenLabel', { count: formatNumberLocale(takenToday) })}</span>
              <span>{t('dashboard.skippedLabel', { count: formatNumberLocale(skippedToday) })}</span>
              <span>{t('dashboard.missedLabel', { count: formatNumberLocale(missedToday) })}</span>
            </div>
          </div>
        </div>
      </section>

      {/* KPI Metrics Row */}
      <section className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          label={t('dashboard.activeMedicines')}
          value={formatNumberLocale(activeMedicines.length)}
          sublabel={t('dashboard.currentlyScheduled')}
          icon={Pill}
          tone="teal"
          onClick={() => navigate('/medicines')}
        />
        <StatCard
          label={t('dashboard.takenToday')}
          value={formatNumberLocale(takenToday)}
          sublabel={t('dashboard.ofScheduled', { count: formatNumberLocale(totalToday) })}
          icon={CheckCircle2}
          tone="emerald"
          progress={progressPct}
          onClick={() => navigate('/reminders')}
        />
        <StatCard
          label={t('dashboard.skippedToday')}
          value={formatNumberLocale(skippedToday)}
          sublabel={t('dashboard.explicitlySkipped')}
          icon={SkipForward}
          tone="amber"
          onClick={() => navigate('/reminders')}
        />
        <StatCard
          label={t('dashboard.missedToday')}
          value={formatNumberLocale(missedToday)}
          sublabel={missedToday > 0 ? t('dashboard.fullView') : t('dashboard.allCaughtUp')}
          icon={AlertCircle}
          tone={missedToday > 0 ? 'rose' : 'slate'}
          onClick={() => navigate('/reminders')}
        />
      </section>

      {/* Quick Actions */}
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {[
          { to: '/upload', icon: FileUp, title: t('dashboard.quickVerify'), desc: t('dashboard.quickVerifyDesc'), tone: 'bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300' },
          { to: '/reminders', icon: BellRing, title: t('dashboard.quickReminders'), desc: t('dashboard.quickRemindersDesc'), tone: 'bg-sky-50 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300' },
          { to: '/assistant', icon: Bot, title: t('dashboard.quickAssistant'), desc: t('dashboard.quickAssistantDesc'), tone: 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300' },
          { to: '/reports', icon: BarChart3, title: t('dashboard.quickReports'), desc: t('dashboard.quickReportsDesc'), tone: 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300' },
        ].map(({ to, icon: Icon, title, desc, tone }) => (
          <Link
            key={to}
            to={to}
            className="card card-hover group flex items-center gap-3.5 p-4"
          >
            <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone}`}>
              <Icon size={19} />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-slate-900 dark:text-white">{title}</p>
              <p className="truncate text-xs text-slate-500 dark:text-slate-400">{desc}</p>
            </div>
            <ArrowRight size={15} className="shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-teal-600 dark:text-slate-600" />
          </Link>
        ))}
      </section>

      {/* Main Content Grid */}
      <div className="grid gap-6 xl:grid-cols-[1.25fr_1fr]">
        {/* Today's Timeline */}
        <Card className="space-y-4">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                {t('dashboard.todayTimeline')}
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {t('reminders.subtitle')}
              </p>
            </div>
            <Link to="/reminders" className="text-xs font-semibold text-teal-700 hover:underline dark:text-teal-400">
              {t('dashboard.fullView')}
            </Link>
          </div>
          <DoseTimeline
            doses={todaySchedule}
            completedTreatments={getCompletedTreatmentsForDate(todayStr)}
            onAction={setDoseStatus}
            isLive={isLive}
            compact
            emptyTitle={t('dashboard.noDosesTitle')}
            emptyDescription={t('dashboard.noDosesDesc')}
            emptyAction={
              <Link to="/medicines" className="btn btn-sm">
                <Plus size={15} />
                {t('dashboard.addMedicine')}
              </Link>
            }
          />
        </Card>

        {/* Right column: Weekly Chart + Activity */}
        <div className="space-y-6">
          <Card className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                  {t('dashboard.weeklyAdherence')}
                </h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {t('dashboard.adherenceExplain')}
                </p>
              </div>
              <span className="rounded-xl bg-teal-50 px-3 py-1 font-display text-lg font-bold tabular-nums text-teal-800 dark:bg-teal-950/60 dark:text-teal-300">
                {weeklyTotals.adherence === null ? '—' : `${weeklyTotals.adherence}%`}
              </span>
            </div>
            <AdherenceBarChart data={weeklySeries} height={240} />
          </Card>

          <Card className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                {t('dashboard.recentActivity')}
              </h2>
              {isDemo && <Badge status="Demo">{t('status.Demo')}</Badge>}
            </div>
            {activity.length === 0 ? (
              <EmptyState
                icon={Activity}
                title={t('dashboard.recentActivity')}
                description={t('dashboard.noActivity')}
                className="py-8"
              />
            ) : (
              <ul className="space-y-3">
                {activity.slice(0, 6).map(item => {
                  const Icon = ACTIVITY_ICONS[item.type] || Activity
                  return (
                    <li key={item.id} className="flex items-start gap-3">
                      <div className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-teal-700 dark:bg-slate-800 dark:text-teal-300">
                        <Icon size={14} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-sm text-slate-700 dark:text-slate-200">{item.text}</p>
                        <p className="text-[11px] text-slate-400 dark:text-slate-500">
                          {new Date(item.timestamp).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })} · {formatTimestamp(item.timestamp)}
                        </p>
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </Card>
        </div>
      </div>
    </div>
  )
}
