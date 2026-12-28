import { useEffect, useState } from 'react'
import { CalendarDays, Plus, Trash2, MapPin, Clock, CheckCircle2, XCircle, Stethoscope } from 'lucide-react'
import { AlertBanner, Badge, Button, Card, EmptyState, PageHeader } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { appointmentService, familyProfileService } from '../services/platformService'

const EMPTY_FORM = {
  doctor_name: '',
  specialty: '',
  family_profile_id: '',
  appointment_date: '',
  appointment_time: '10:00',
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata',
  location: '',
  notes: '',
  reminder_minutes_before: 60,
}

export default function Appointments() {
  const { isLive } = useAuth()
  const { notify } = useToast()
  const { t } = useTranslation()

  const [appointments, setAppointments] = useState([])
  const [familyProfiles, setFamilyProfiles] = useState([])
  const [loading, setLoading] = useState(false)
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState(EMPTY_FORM)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const loadData = async () => {
    if (!isLive) return
    setLoading(true)
    try {
      const [appts, fams] = await Promise.all([
        appointmentService.list(),
        familyProfileService.list().catch(() => []),
      ])
      setAppointments(appts)
      setFamilyProfiles(fams)
    } catch (err) {
      setError(err.message || 'Unable to load appointments.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [isLive])

  const handleSave = async e => {
    e.preventDefault()
    if (!isLive) {
      setError('Sign in with your account to save doctor appointments.')
      return
    }
    setSaving(true)
    setError('')
    try {
      const payload = {
        ...form,
        family_profile_id: form.family_profile_id || null,
        reminder_minutes_before: Number(form.reminder_minutes_before) || 60,
      }
      await appointmentService.create(payload)
      setForm(EMPTY_FORM)
      setShowForm(false)
      notify({ title: 'Appointment scheduled', message: 'A reminder notification will be generated before your visit.', type: 'success' })
      await loadData()
    } catch (err) {
      setError(err.message || 'Failed to save appointment.')
    } finally {
      setSaving(false)
    }
  }

  const handleStatus = async (id, status) => {
    try {
      await appointmentService.update(id, { status })
      await loadData()
      notify({ title: `Appointment marked ${status}`, type: 'info' })
    } catch (err) {
      notify({ title: 'Update failed', message: err.message, type: 'error' })
    }
  }

  const handleDelete = async id => {
    try {
      await appointmentService.remove(id)
      setAppointments(prev => prev.filter(a => a.id !== id))
      notify({ title: 'Appointment removed', type: 'info' })
    } catch (err) {
      notify({ title: 'Delete failed', message: err.message, type: 'error' })
    }
  }

  const famMap = Object.fromEntries(familyProfiles.map(f => [f.id, f.full_name]))
  const upcoming = appointments.filter(a => a.status === 'scheduled')
  const history = appointments.filter(a => a.status !== 'scheduled')

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('appointments.title')}
        subtitle={t('appointments.subtitle')}
        actions={
          <Button onClick={() => setShowForm(s => !s)}>
            <Plus size={16} /> {showForm ? t('appointments.closeFormBtn') : t('appointments.newBtn')}
          </Button>
        }
      />

      {error && <AlertBanner tone="danger">{error}</AlertBanner>}

      {showForm && (
        <Card>
          <form onSubmit={handleSave} className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.doctorName')} *</label>
              <input
                required
                value={form.doctor_name}
                onChange={e => setForm(f => ({ ...f, doctor_name: e.target.value }))}
                placeholder="Dr. Ananya Rao"
                className="mt-1 h-10 w-full rounded-xl border border-slate-200 px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.specialty')}</label>
              <input
                value={form.specialty}
                onChange={e => setForm(f => ({ ...f, specialty: e.target.value }))}
                placeholder="General Physician"
                className="mt-1 h-10 w-full rounded-xl border border-slate-200 px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.date')} *</label>
              <input
                type="date"
                required
                value={form.appointment_date}
                onChange={e => setForm(f => ({ ...f, appointment_date: e.target.value }))}
                className="mt-1 h-10 w-full rounded-xl border border-slate-200 px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.time')} *</label>
              <input
                type="time"
                required
                value={form.appointment_time}
                onChange={e => setForm(f => ({ ...f, appointment_time: e.target.value }))}
                className="mt-1 h-10 w-full rounded-xl border border-slate-200 px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.location')}</label>
              <input
                value={form.location}
                onChange={e => setForm(f => ({ ...f, location: e.target.value }))}
                placeholder="City Care Hospital"
                className="mt-1 h-10 w-full rounded-xl border border-slate-200 px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.remindBefore')}</label>
              <select
                value={form.reminder_minutes_before}
                onChange={e => setForm(f => ({ ...f, reminder_minutes_before: Number(e.target.value) }))}
                className="mt-1 h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              >
                <option value={30}>{t('appointments.remind30m')}</option>
                <option value={60}>{t('appointments.remind1h')}</option>
                <option value={180}>{t('appointments.remind3h')}</option>
                <option value={1440}>{t('appointments.remind1d')}</option>
              </select>
            </div>
            {familyProfiles.length > 0 && (
              <div>
                <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.familyMember')}</label>
                <select
                  value={form.family_profile_id}
                  onChange={e => setForm(f => ({ ...f, family_profile_id: e.target.value }))}
                  className="mt-1 h-10 w-full rounded-xl border border-slate-200 bg-white px-3 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                >
                  <option value="">{t('common.self')}</option>
                  {familyProfiles.map(fp => (
                    <option key={fp.id} value={fp.id}>{fp.full_name} ({fp.relationship})</option>
                  ))}
                </select>
              </div>
            )}
            <div className="sm:col-span-2">
              <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">{t('appointments.notes')}</label>
              <textarea
                rows={2}
                value={form.notes}
                onChange={e => setForm(f => ({ ...f, notes: e.target.value }))}
                className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <div className="sm:col-span-2 flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={() => setShowForm(false)}>{t('common.cancel')}</Button>
              <Button type="submit" loading={saving}>{t('appointments.saveBtn')}</Button>
            </div>
          </form>
        </Card>
      )}

      {loading ? (
        <p className="text-center text-sm text-slate-500">{t('common.loading')}</p>
      ) : upcoming.length === 0 ? (
        <EmptyState
          icon={CalendarDays}
          title={t('appointments.emptyTitle')}
          description={t('appointments.emptyDesc')}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {upcoming.map(appt => (
            <Card key={appt.id} className="space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="flex items-center gap-2 font-display text-base font-bold text-slate-900 dark:text-white">
                    <Stethoscope size={16} className="text-teal-700" />
                    {appt.doctor_name}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {appt.specialty || ''}
                    {appt.family_profile_id && famMap[appt.family_profile_id] ? ` · ${famMap[appt.family_profile_id]}` : ''}
                  </p>
                </div>
                <Badge status="Scheduled" />
              </div>
              <div className="space-y-1 text-xs text-slate-600 dark:text-slate-300">
                <p className="flex items-center gap-2"><Clock size={13} /> {appt.appointment_date} · {appt.appointment_time} ({appt.timezone})</p>
                {appt.location && <p className="flex items-center gap-2"><MapPin size={13} /> {appt.location}</p>}
                {appt.notes && <p className="mt-1 rounded-lg bg-slate-50 p-2 dark:bg-slate-900">{appt.notes}</p>}
              </div>
              <div className="flex flex-wrap justify-end gap-2 pt-1">
                <Button size="sm" variant="secondary" onClick={() => handleStatus(appt.id, 'completed')}>
                  <CheckCircle2 size={13} /> {t('appointments.completeBtn')}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => handleStatus(appt.id, 'cancelled')}>
                  <XCircle size={13} /> {t('appointments.cancelBtn')}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => handleDelete(appt.id)}>
                  <Trash2 size={13} className="text-rose-500" />
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}

      {history.length > 0 && (
        <Card className="space-y-3">
          <h3 className="font-display text-sm font-bold text-slate-900 dark:text-white">{t('appointments.historyTitle', { count: history.length })}</h3>
          <div className="divide-y divide-slate-100 text-xs dark:divide-slate-800">
            {history.map(a => (
              <div key={a.id} className="flex items-center justify-between gap-3 py-2.5">
                <div>
                  <p className="font-semibold text-slate-900 dark:text-white">{a.doctor_name}</p>
                  <p className="text-slate-500">{a.appointment_date} at {a.appointment_time}</p>
                </div>
                <Badge status={a.status === 'completed' ? 'Taken' : 'Skipped'}>{a.status}</Badge>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}
