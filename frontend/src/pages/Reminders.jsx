import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ChevronLeft,
  ChevronRight,
  Calendar,
  Plus,
  BellOff,
  CheckCircle2,
  SkipForward,
  AlertCircle,
  Clock,
  History,
  ListChecks,
  Edit3,
  Pause,
  Play,
  Trash2,
} from 'lucide-react'
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  Modal,
  PageHeader,
  SelectField,
  StatCard,
} from '../components/ui'
import { DoseTimeline } from '../components/medication/DoseTimeline'
import { PrescriptionReminderPlanner } from '../components/medication/PrescriptionReminderPlanner'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { useTranslation } from '../i18n/I18nContext'
import { TIMEZONES } from '../lib/constants'
import { addDays, formatDate, formatRelativeDateLabel, formatTimestamp, getLocalDateStr } from '../lib/utils'

const FILTER_TABS = ['All', 'Upcoming', 'Due now', 'Scheduled', 'Taken', 'Skipped', 'Missed']
const WEEKDAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function getEmptyReminderForm(defaultMedId, timezone) {
  return {
    medicine_id: defaultMedId || '',
    title: '',
    reminder_time: '09:00',
    timezone: timezone || 'Asia/Kolkata',
    recurrence_type: 'daily',
    weekdays: [0, 1, 2, 3, 4],
    start_date: getLocalDateStr(),
    end_date: '',
    is_active: true,
  }
}

export default function Reminders() {
  const { isDemo, isLive } = useAuth()
  const { t, translateStatus } = useTranslation()
  const {
    todayStr,
    prescriptions,
    medicines,
    reminders,
    medicationLogs,
    activeTimezone,
    getScheduleForDate,
    getCompletedTreatmentsForDate,
    setDoseStatus,
    createReminder,
    updateReminder,
    toggleReminderStatus,
    deleteReminder,
    createRemindersFromPrescription,
  } = useAppData()

  const [selectedDate, setSelectedDate] = useState(todayStr)
  const [statusFilter, setStatusFilter] = useState('All')
  const [viewMode, setViewMode] = useState('timeline') // timeline | manage | history
  const [plannerRxId, setPlannerRxId] = useState(null)

  // Live Reminder CRUD modal state
  const [remModalOpen, setRemModalOpen] = useState(false)
  const [editingRem, setEditingRem] = useState(null)
  const [deletingRem, setDeletingRem] = useState(null)
  const [remForm, setRemForm] = useState(() => getEmptyReminderForm('', activeTimezone))
  const [remError, setRemError] = useState('')
  const [remSaving, setRemSaving] = useState(false)

  const medById = useMemo(() => {
    const map = new Map()
    medicines.forEach(m => map.set(m.id, m))
    return map
  }, [medicines])

  // Identify confirmed prescriptions whose prescription-derived medicines do not all have reminders yet
  const pendingConfirmedRxs = useMemo(() => {
    if (!isLive) return []
    const remMedIds = new Set(reminders.map(r => r.medicine_id))
    return prescriptions.filter(rx => {
      if (rx.verification_status !== 'confirmed') return false
      const ids = rx.created_medicine_ids || []
      return ids.length > 0 && ids.some(mid => !remMedIds.has(mid))
    })
  }, [isLive, prescriptions, reminders])

  const daySchedule = useMemo(
    () => getScheduleForDate(selectedDate),
    [getScheduleForDate, selectedDate]
  )

  const completedTreatments = useMemo(
    () => getCompletedTreatmentsForDate(selectedDate),
    [getCompletedTreatmentsForDate, selectedDate]
  )

  const counts = useMemo(
    () => ({
      All: daySchedule.length,
      Upcoming: daySchedule.filter(d => d.status === 'Upcoming').length,
      'Due now': daySchedule.filter(d => d.status === 'Due now').length,
      Scheduled: daySchedule.filter(d => d.status === 'Scheduled').length,
      Taken: daySchedule.filter(d => d.status === 'Taken').length,
      Skipped: daySchedule.filter(d => d.status === 'Skipped').length,
      Missed: daySchedule.filter(d => d.status === 'Missed').length,
    }),
    [daySchedule]
  )

  const visibleDoses = useMemo(
    () => (statusFilter === 'All' ? daySchedule : daySchedule.filter(d => d.status === statusFilter)),
    [daySchedule, statusFilter]
  )

  const historyRows = useMemo(() => {
    if (isLive) {
      return medicationLogs.map(log => {
        const med = medById.get(log.medicine_id)
        const refIso = log.scheduled_at || log.recorded_at
        const dt = refIso ? new Date(refIso) : null
        return {
          slotKey: log.id,
          logId: log.id,
          medicineId: log.medicine_id,
          reminderId: log.reminder_id,
          scheduledAtUtc: log.scheduled_at || log.recorded_at,
          dateStr: dt ? getLocalDateStr(dt) : todayStr,
          time: dt ? `${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}` : '—',
          name: med?.name || 'Medicine',
          dosage: med?.dosage_strength || '',
          status: log.status,
          actionAt: log.recorded_at,
          autoMarkedMissed: Boolean(log.auto_marked_missed),
        }
      })
    }
    const entries = []
    for (let i = 0; i < 7; i += 1) {
      const dStr = addDays(todayStr, -i)
      getScheduleForDate(dStr)
        .filter(d => d.status === 'Taken' || d.status === 'Skipped' || d.status === 'Missed')
        .forEach(item => entries.push(item))
    }
    return entries.sort((a, b) => (a.dateStr !== b.dateStr ? b.dateStr.localeCompare(a.dateStr) : b.time.localeCompare(a.time)))
  }, [isLive, medicationLogs, medById, todayStr, getScheduleForDate])

  const openCreateReminder = () => {
    setEditingRem(null)
    setRemError('')
    const firstActive = medicines.find(m => m.status === 'Active') || medicines[0]
    const initial = getEmptyReminderForm(firstActive?.id || '', activeTimezone)
    if (firstActive) {
      initial.title = `${firstActive.name}${firstActive.dosage_strength ? ` ${firstActive.dosage_strength}` : ''}`
    }
    setRemForm(initial)
    setRemModalOpen(true)
  }

  const openEditReminder = rem => {
    setEditingRem(rem)
    setRemError('')
    setRemForm({
      medicine_id: rem.medicine_id,
      title: rem.title,
      reminder_time: rem.reminder_time,
      timezone: rem.timezone,
      recurrence_type: rem.recurrence_type,
      weekdays: rem.weekdays?.length ? [...rem.weekdays] : [0],
      start_date: rem.start_date,
      end_date: rem.end_date || '',
      is_active: Boolean(rem.is_active),
    })
    setRemModalOpen(true)
  }

  const toggleWeekday = dayIdx => {
    setRemForm(prev => {
      const exists = prev.weekdays.includes(dayIdx)
      return {
        ...prev,
        weekdays: exists ? prev.weekdays.filter(d => d !== dayIdx) : [...prev.weekdays, dayIdx].sort(),
      }
    })
  }

  const handleSaveReminder = async e => {
    e.preventDefault()
    setRemError('')
    if (!remForm.medicine_id) return setRemError('Select a medicine.')
    if (!remForm.title.trim()) return setRemError('Enter a reminder title.')
    if (!remForm.start_date) return setRemError('Select a start date.')
    if (remForm.end_date && remForm.end_date < remForm.start_date) {
      return setRemError('End date cannot precede start date.')
    }
    if (['weekly', 'custom_weekdays'].includes(remForm.recurrence_type) && remForm.weekdays.length === 0) {
      return setRemError('Choose at least one weekday.')
    }

    setRemSaving(true)
    try {
      const payload = {
        medicine_id: remForm.medicine_id,
        title: remForm.title.trim(),
        reminder_time: remForm.reminder_time,
        timezone: remForm.timezone,
        recurrence_type: remForm.recurrence_type,
        weekdays: ['weekly', 'custom_weekdays'].includes(remForm.recurrence_type) ? remForm.weekdays : [],
        start_date: remForm.start_date,
        end_date: remForm.end_date || null,
        is_active: remForm.is_active,
      }
      if (editingRem) {
        const { medicine_id: _unused, ...updatePayload } = payload
        await updateReminder(editingRem.id, updatePayload)
      } else {
        await createReminder(payload)
      }
      setRemModalOpen(false)
    } catch (err) {
      setRemError(err.message || 'Could not save reminder.')
    } finally {
      setRemSaving(false)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('reminders.title')}
        subtitle={t('reminders.subtitle')}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
        actions={
          <>
            <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900">
              {[
                ['timeline', t('reminders.viewTimeline'), Clock],
                ...(isLive ? [['manage', `${t('reminders.viewManage')} (${reminders.length})`, ListChecks]] : []),
                ['history', t('reminders.viewHistory'), History],
              ].map(([id, label, Icon]) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setViewMode(id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                    viewMode === id ? 'bg-teal-700 text-white' : 'text-slate-600 dark:text-slate-300'
                  }`}
                >
                  <Icon size={14} />
                  {label}
                </button>
              ))}
            </div>
            {isLive ? (
              <Button onClick={openCreateReminder} disabled={medicines.length === 0}>
                <Plus size={16} />
                {t('reminders.addReminder')}
              </Button>
            ) : (
              <Link to="/medicines" className="btn">
                <Plus size={16} />
                {t('medicines.addMedicine')}
              </Link>
            )}
          </>
        }
      />

      <AlertBanner variant="info" title={t('reminders.title')}>
        {t('reminders.legendExplain')}
      </AlertBanner>

      {isLive && pendingConfirmedRxs.length > 0 && (
        <Card className="flex flex-wrap items-center justify-between gap-3 border-teal-200 bg-teal-50/50 p-4 dark:border-teal-900 dark:bg-teal-950/20">
          <div className="space-y-0.5">
            <p className="text-sm font-bold text-slate-900 dark:text-white">
              Confirmed prescription awaiting reminder times
            </p>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              {pendingConfirmedRxs[0].original_filename} has confirmed medicines without active reminder slots. Choose exact times to activate reminders.
            </p>
          </div>
          <Button size="sm" onClick={() => setPlannerRxId(pendingConfirmedRxs[0].id)}>
            <Plus size={14} />
            Set Reminder Times
          </Button>
        </Card>
      )}

      {viewMode === 'manage' && isLive ? (
        reminders.length === 0 ? (
          <EmptyState
            icon={ListChecks}
            title={t('reminders.emptyTitle')}
            description={t('reminders.emptyDesc')}
            action={
              medicines.length > 0 ? (
                <Button onClick={openCreateReminder}>
                  <Plus size={15} /> {t('reminders.addReminder')}
                </Button>
              ) : (
                <Link to="/medicines" className="btn btn-sm">{t('reminders.addMedicineFirst')}</Link>
              )
            }
          />
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {reminders.map(rem => {
              const med = medById.get(rem.medicine_id)
              return (
                <Card key={rem.id} className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h2 className="font-display text-base font-bold text-slate-900 dark:text-white">{rem.title}</h2>
                      <p className="text-xs text-slate-500">
                        {med?.name || 'Medicine'} · <span className="font-semibold tabular-nums">{rem.reminder_time}</span> ({rem.timezone})
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center justify-end gap-1.5">
                      <Badge status={rem.source_type === 'prescription_confirmed' ? 'Prescription' : 'Manual'}>
                        {rem.source_type === 'prescription_confirmed' ? 'Prescription' : 'Manual'}
                      </Badge>
                      <Badge status={rem.is_active ? 'Active' : 'Paused'} dot />
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2 text-xs text-slate-600 dark:text-slate-300">
                    {(rem.food_instructions || med?.food_instructions) && (
                      <span className="rounded-lg bg-teal-50 px-2.5 py-1 font-semibold text-teal-800 dark:bg-teal-950/60 dark:text-teal-200">
                        {rem.food_instructions || med?.food_instructions}
                      </span>
                    )}
                    {med?.frequency && (
                      <span className="rounded-lg bg-slate-100 px-2.5 py-1 font-medium dark:bg-slate-800">
                        {med.frequency}
                      </span>
                    )}
                    <span className="rounded-lg bg-slate-100 px-2.5 py-1 font-medium capitalize dark:bg-slate-800">
                      {rem.recurrence_type.replace(/_/g, ' ')}
                    </span>
                    {rem.weekdays?.length > 0 && (
                      <span className="rounded-lg bg-slate-100 px-2.5 py-1 dark:bg-slate-800">
                        {rem.weekdays.map(w => WEEKDAY_LABELS[w]).join(', ')}
                      </span>
                    )}
                    <span className="rounded-lg bg-slate-100 px-2.5 py-1 dark:bg-slate-800">
                      {formatDate(rem.start_date)}{rem.end_date ? ` → ${formatDate(rem.end_date)}` : ' (ongoing)'}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                    <Button size="sm" variant="secondary" onClick={() => openEditReminder(rem)}>
                      <Edit3 size={13} /> Edit
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => toggleReminderStatus(rem.id, !rem.is_active)}>
                      {rem.is_active ? <Pause size={13} /> : <Play size={13} />}
                      {rem.is_active ? 'Pause' : 'Resume'}
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="ml-auto text-slate-400 hover:!text-rose-600"
                      onClick={() => setDeletingRem(rem)}
                    >
                      <Trash2 size={14} />
                    </Button>
                  </div>
                </Card>
              )
            })}
          </div>
        )
      ) : viewMode === 'timeline' ? (
        <>
          <Card className="flex flex-col gap-4 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-2">
              <Button size="sm" variant="secondary" aria-label={t('reminders.prevDay')} onClick={() => setSelectedDate(d => addDays(d, -1))}>
                <ChevronLeft size={16} />
              </Button>
              <div className="min-w-[160px] text-center">
                <p className="font-display text-base font-bold text-slate-900 dark:text-white">
                  {formatRelativeDateLabel(selectedDate, todayStr)}
                </p>
                <p className="text-xs text-slate-500">
                  {formatDate(selectedDate, { weekday: 'long', day: 'numeric', month: 'short', year: 'numeric' })}
                </p>
              </div>
              <Button size="sm" variant="secondary" aria-label={t('reminders.nextDay')} onClick={() => setSelectedDate(d => addDays(d, 1))}>
                <ChevronRight size={16} />
              </Button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {selectedDate !== todayStr && (
                <Button size="sm" variant="secondary" onClick={() => setSelectedDate(todayStr)}>
                  {t('reminders.todayBtn')}
                </Button>
              )}
              <div className="relative">
                <Calendar size={14} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
                <input
                  type="date"
                  value={selectedDate}
                  aria-label={t('reminders.pickDate')}
                  onChange={e => e.target.value && setSelectedDate(e.target.value)}
                  className="input !w-auto !pl-9 py-1.5 text-xs"
                />
              </div>
            </div>
          </Card>

          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <StatCard label={t('status.Upcoming')} value={counts.Upcoming + counts['Due now'] + counts.Scheduled} icon={Clock} tone="blue" />
            <StatCard label={t('status.Taken')} value={counts.Taken} icon={CheckCircle2} tone="emerald" />
            <StatCard label={t('status.Skipped')} value={counts.Skipped} icon={SkipForward} tone="amber" />
            <StatCard label={t('status.Missed')} value={counts.Missed} icon={AlertCircle} tone={counts.Missed > 0 ? 'rose' : 'slate'} />
          </div>

          <div className="flex flex-wrap gap-2">
            {FILTER_TABS.map(tab => (
              <button
                key={tab}
                type="button"
                onClick={() => setStatusFilter(tab)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
                  statusFilter === tab
                    ? 'bg-teal-700 text-white shadow-sm'
                    : 'border border-slate-200 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300'
                }`}
              >
                {tab === 'All' ? t('common.all') : translateStatus(tab)}
                <span className={`rounded-full px-1.5 py-0.5 text-[11px] tabular-nums ${statusFilter === tab ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'}`}>
                  {counts[tab]}
                </span>
              </button>
            ))}
          </div>

          <Card className="space-y-3">
            {isLive && selectedDate < todayStr && (
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Showing recorded and missed medication logs for this past date.
              </p>
            )}
            <DoseTimeline
              doses={visibleDoses}
              completedTreatments={completedTreatments}
              onAction={setDoseStatus}
              isLive={isLive}
              emptyTitle={
                statusFilter === 'All'
                  ? `No reminders for ${formatRelativeDateLabel(selectedDate, todayStr)}`
                  : `No ${statusFilter.toLowerCase()} doses on this date`
              }
              emptyAction={
                isLive && medicines.length > 0 ? (
                  <Button size="sm" onClick={openCreateReminder}>
                    <Plus size={14} /> Create Reminder
                  </Button>
                ) : (
                  <Link to="/medicines" className="btn btn-sm">
                    <Plus size={14} /> Manage Medicines
                  </Link>
                )
              }
            />
          </Card>
        </>
      ) : (
        <Card className="overflow-hidden p-0">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
            <div>
              <h2 className="font-display text-base font-bold text-slate-900 dark:text-white">
                {isLive ? 'Medication Log History' : '7-Day Dose History (Demo)'}
              </h2>
              <p className="text-xs text-slate-500">
                Explicitly correct a recorded log if needed (never deletes audit history).
              </p>
            </div>
            <Badge status="Manual">{historyRows.length} records</Badge>
          </div>

          {historyRows.length === 0 ? (
            <div className="p-8 text-center">
              <BellOff size={28} className="mx-auto text-slate-400" />
              <p className="mt-2 text-sm text-slate-500">{t('reminders.noLogsYet')}</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:border-slate-800 dark:bg-slate-900/70">
                  <tr>
                    <th className="px-5 py-3">{t('reminders.fieldTime')}</th>
                    <th className="px-5 py-3">{t('reminders.colMedicine')}</th>
                    <th className="px-5 py-3">{t('reminders.colStatus')}</th>
                    <th className="px-5 py-3">{t('reminders.colLoggedAt')}</th>
                    <th className="px-5 py-3 text-right">{t('reminders.colCorrection')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {historyRows.map(entry => (
                    <tr key={entry.slotKey} className="hover:bg-slate-50/70 dark:hover:bg-slate-900/40">
                      <td className="px-5 py-3.5">
                        <p className="font-medium">{formatRelativeDateLabel(entry.dateStr, todayStr)}</p>
                        <p className="text-xs tabular-nums text-slate-500">{entry.time}</p>
                      </td>
                      <td className="px-5 py-3.5">
                        <p className="font-semibold">{entry.name}</p>
                        <p className="text-xs text-slate-500">{entry.dosage}</p>
                      </td>
                      <td className="px-5 py-3.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge status={entry.status} dot />
                          {entry.autoMarkedMissed && (
                            <span className="text-[11px] text-slate-500">(auto missed)</span>
                          )}
                        </div>
                      </td>
                      <td className="px-5 py-3.5 text-xs text-slate-500">
                        {entry.actionAt ? formatTimestamp(entry.actionAt) : '—'}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="flex justify-end gap-2">
                          {entry.status !== 'Taken' && (
                            <Button size="sm" variant="secondary" onClick={() => setDoseStatus(entry.slotKey, 'Taken', entry)}>
                              Mark Taken
                            </Button>
                          )}
                          {entry.status !== 'Skipped' && (
                            <Button size="sm" variant="ghost" onClick={() => setDoseStatus(entry.slotKey, 'Skipped', entry)}>
                              Mark Skipped
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* Live Reminder Create / Edit Modal */}
      <Modal
        open={remModalOpen}
        onClose={() => setRemModalOpen(false)}
        title={editingRem ? t('reminders.modalTitleEdit') : t('reminders.modalTitleCreate')}
        subtitle={t('reminders.modalCreateSubtitle')}
        footer={
          <>
            <Button variant="secondary" onClick={() => setRemModalOpen(false)} disabled={remSaving}>{t('common.cancel')}</Button>
            <Button type="submit" form="reminder-form" loading={remSaving}>
              {editingRem ? t('common.save') : t('reminders.addReminder')}
            </Button>
          </>
        }
      >
        <form id="reminder-form" onSubmit={handleSaveReminder} className="space-y-4">
          {remError && <AlertBanner variant="error">{remError}</AlertBanner>}

          <SelectField
            label={t('reminders.fieldMedicine')}
            required
            disabled={Boolean(editingRem)}
            value={remForm.medicine_id}
            options={[
              { value: '', label: `${t('reminders.fieldMedicine')}...` },
              ...medicines.map(m => ({
                value: m.id,
                label: `${m.name}${m.dosage_strength ? ` (${m.dosage_strength})` : ''}`,
              })),
            ]}
            onChange={e => {
              const med = medById.get(e.target.value)
              setRemForm(p => ({
                ...p,
                medicine_id: e.target.value,
                title: p.title || (med ? `${med.name}${med.dosage_strength ? ` ${med.dosage_strength}` : ''}` : ''),
              }))
            }}
          />

          <Field
            label={t('reminders.fieldTitle')}
            required
            placeholder="e.g., Metformin 500 mg (Morning)"
            value={remForm.title}
            onChange={e => setRemForm(p => ({ ...p, title: e.target.value }))}
          />

          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label={t('reminders.fieldTime')}
              type="time"
              required
              value={remForm.reminder_time}
              onChange={e => setRemForm(p => ({ ...p, reminder_time: e.target.value }))}
            />
            <SelectField
              label={t('reminders.fieldTimezone')}
              options={TIMEZONES}
              value={remForm.timezone}
              onChange={e => setRemForm(p => ({ ...p, timezone: e.target.value }))}
            />
            <SelectField
              label={t('reminders.fieldRecurrence')}
              value={remForm.recurrence_type}
              options={[
                { value: 'daily', label: t('reminders.recurrenceDaily') },
                { value: 'weekly', label: 'Weekly' },
                { value: 'custom_weekdays', label: t('reminders.recurrenceWeekdays') },
                { value: 'once', label: 'Once' },
              ]}
              onChange={e => setRemForm(p => ({ ...p, recurrence_type: e.target.value }))}
            />
            <Field
              label={t('reminders.fieldStartDate')}
              type="date"
              required
              value={remForm.start_date}
              onChange={e => setRemForm(p => ({ ...p, start_date: e.target.value }))}
            />
            <Field
              label={t('reminders.fieldEndDateOptional')}
              type="date"
              value={remForm.end_date}
              onChange={e => setRemForm(p => ({ ...p, end_date: e.target.value }))}
            />
          </div>

          {['weekly', 'custom_weekdays'].includes(remForm.recurrence_type) && (
            <div>
              <p className="mb-2 text-xs font-medium text-slate-700 dark:text-slate-300">{t('reminders.selectWeekdays')}</p>
              <div className="flex flex-wrap gap-1.5">
                {WEEKDAY_LABELS.map((label, idx) => {
                  const active = remForm.weekdays.includes(idx)
                  return (
                    <button
                      key={label}
                      type="button"
                      onClick={() => toggleWeekday(idx)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                        active
                          ? 'bg-teal-700 text-white'
                          : 'border border-slate-300 bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
                      }`}
                    >
                      {label}
                    </button>
                  )
                })}
              </div>
            </div>
          )}
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deletingRem)}
        onClose={() => setDeletingRem(null)}
        onConfirm={async () => {
          if (deletingRem) await deleteReminder(deletingRem.id)
          setDeletingRem(null)
        }}
        title={`Delete reminder "${deletingRem?.title || ''}"?`}
        message="This removes the scheduled reminder. Existing medication logs stay preserved."
        confirmLabel="Delete reminder"
      />

      <Modal
        open={Boolean(plannerRxId)}
        onClose={() => setPlannerRxId(null)}
        title={t('reminders.rxPlannerTitle')}
        subtitle={t('reminders.rxPlannerSubtitle')}
        maxWidth="max-w-3xl"
      >
        {plannerRxId && (
          <PrescriptionReminderPlanner
            prescriptionId={plannerRxId}
            defaultTimezone={activeTimezone}
            onCreateReminders={createRemindersFromPrescription}
            onCompleted={() => setTimeout(() => setPlannerRxId(null), 1200)}
            onSkip={() => setPlannerRxId(null)}
          />
        )}
      </Modal>
    </div>
  )
}
