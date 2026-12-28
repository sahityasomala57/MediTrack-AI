import { useEffect, useState } from 'react'
import { BellRing, Calendar, CheckCircle2, Clock, Info, Plus, ShieldCheck, Trash2 } from 'lucide-react'
import { AlertBanner, Badge, Button, Card, Field, SelectField, Spinner } from '../ui'
import { TIMEZONES } from '../../lib/constants'
import { prescriptionService } from '../../services/api'
import { formatDate, getLocalDateStr } from '../../lib/utils'
import { useTranslation } from '../../i18n/I18nContext'

const TYPICAL_TIMES_BY_LABEL = {
  Morning: '08:00',
  'Daily dose': '09:00',
  Midday: '13:00',
  Afternoon: '14:00',
  Evening: '20:00',
  'Evening / Night': '20:00',
  'Evening / Bedtime': '21:30',
  Night: '21:30',
}

export function PrescriptionReminderPlanner({
  prescriptionId,
  defaultTimezone = 'Asia/Kolkata',
  onCreateReminders,
  onCompleted,
  onSkip,
}) {
  const { t } = useTranslation()
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [submitError, setSubmitError] = useState('')
  const [saving, setSaving] = useState(false)
  const [proposalResp, setProposalResp] = useState(null)
  const [timezone, setTimezone] = useState(defaultTimezone || 'Asia/Kolkata')
  const [draftItems, setDraftItems] = useState([])
  const [createdResult, setCreatedResult] = useState(null)

  const todayStr = getLocalDateStr()

  useEffect(() => {
    if (!prescriptionId) return undefined
    let active = true
    setLoading(true)
    setLoadError('')
    setCreatedResult(null)
    prescriptionService
      .getReminderProposals(prescriptionId)
      .then(data => {
        if (!active) return
        setProposalResp(data)
        const initialDrafts = (data?.proposals || []).map(p => {
          const baseSlots =
            p.proposed_slots?.length > 0
              ? p.proposed_slots.map(s => ({ label: s.slot_label, time: '' }))
              : [{ label: 'Daily dose', time: '' }]
          return {
            medicine_id: p.medicine_id,
            medicine_name: p.medicine_name,
            strength: p.strength,
            frequency: p.frequency,
            duration: p.duration,
            food_instructions: p.food_instructions || '',
            dosage_instructions: p.dosage_instructions || '',
            frequency_understood: p.frequency_understood,
            duration_days: p.duration_days,
            duration_missing: p.duration_missing,
            already_has_reminders: p.already_has_reminders,
            existing_times: p.existing_times || [],
            start_date_source: p.start_date_source,
            notes: p.notes,
            include: !p.already_has_reminders,
            replace_existing: false,
            start_date: p.start_date || todayStr,
            end_date: p.proposed_end_date || '',
            slots: baseSlots,
          }
        })
        setDraftItems(initialDrafts)
      })
      .catch(err => {
        if (active) setLoadError(err.message || 'Unable to prepare reminder schedule.')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [prescriptionId, todayStr])

  const updateItem = (medicineId, updater) => {
    setDraftItems(prev =>
      prev.map(item => (item.medicine_id === medicineId ? updater(item) : item))
    )
    setSubmitError('')
  }

  const fillSuggestedTimesForItem = item => {
    updateItem(item.medicine_id, cur => ({
      ...cur,
      slots: cur.slots.map((s, idx) => ({
        ...s,
        time: s.time || TYPICAL_TIMES_BY_LABEL[s.label] || `${String(8 + idx * 4).padStart(2, '0')}:00`,
      })),
    }))
  }

  const handleSubmit = async e => {
    e.preventDefault()
    setSubmitError('')
    const selected = draftItems.filter(d => d.include)
    if (selected.length === 0) {
      setSubmitError('Select at least one medicine or click Skip for now.')
      return
    }

    for (const item of selected) {
      const validTimes = item.slots.map(s => s.time.trim()).filter(Boolean)
      if (validTimes.length !== item.slots.length) {
        setSubmitError(`Select an explicit clock time for every dose slot of ${item.medicine_name}.`)
        return
      }
      if (!item.start_date) {
        setSubmitError(`Select a start date for ${item.medicine_name}.`)
        return
      }
      if (item.end_date && item.end_date < item.start_date) {
        setSubmitError(`End date cannot precede start date for ${item.medicine_name}.`)
        return
      }
    }

    setSaving(true)
    try {
      const payload = {
        timezone,
        items: selected.map(item => ({
          medicine_id: item.medicine_id,
          schedule_times: item.slots.map(s => s.time.trim()),
          start_date: item.start_date,
          end_date: item.end_date || null,
          food_instructions: item.food_instructions.trim() || null,
          recurrence_type: 'daily',
          replace_existing: Boolean(item.already_has_reminders && item.replace_existing),
        })),
      }
      const res = await onCreateReminders(prescriptionId, payload)
      setCreatedResult(res)
      if (onCompleted) onCompleted(res)
    } catch (err) {
      setSubmitError(err.message || 'Could not create reminders.')
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return (
      <Card className="flex items-center justify-center gap-2.5 py-8 text-sm text-slate-500">
        <Spinner size={18} />
        Preparing schedule options from your confirmed prescription...
      </Card>
    )
  }

  if (loadError) {
    return <AlertBanner variant="error">{loadError}</AlertBanner>
  }

  if (!proposalResp || draftItems.length === 0) {
    return null
  }

  if (createdResult) {
    const count = createdResult.created_reminders?.length || 0
    return (
      <Card className="space-y-4 border-emerald-200 bg-emerald-50/40 text-left dark:border-emerald-900 dark:bg-emerald-950/20">
        <div className="flex items-center gap-2.5 text-emerald-800 dark:text-emerald-200">
          <CheckCircle2 size={20} />
          <h3 className="font-display text-base font-bold">
            {count > 0
              ? `${count} medication reminder${count === 1 ? '' : 's'} created`
              : 'Existing reminder schedule preserved'}
          </h3>
        </div>
        {createdResult.created_reminders?.length > 0 && (
          <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-200">
            {createdResult.created_reminders.map(r => (
              <li key={r.id} className="flex flex-wrap items-center gap-2 rounded-lg bg-white/80 px-3 py-2 dark:bg-slate-900/60">
                <Clock size={13} className="text-teal-600" />
                <strong>{r.title}</strong> at <span className="font-semibold tabular-nums">{r.reminder_time}</span>
                {r.food_instructions && <Badge status="Verified">{r.food_instructions}</Badge>}
                <span className="text-slate-500">
                  · {formatDate(r.start_date)}{r.end_date ? ` → ${formatDate(r.end_date)}` : ' (ongoing)'}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    )
  }

  return (
    <Card className="space-y-5 text-left">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4 dark:border-slate-800">
        <div>
          <div className="flex items-center gap-2">
            <BellRing size={18} className="text-teal-700 dark:text-teal-400" />
            <h3 className="font-display text-lg font-bold text-slate-900 dark:text-white">
              Set Reminder Times from Prescription
            </h3>
          </div>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Confirmed frequency and duration determine daily slots below. Choose your exact reminder clock times before saving.
          </p>
        </div>
        <div className="w-full sm:w-56">
          <SelectField
            label={t('reminders.scheduleTimezone')}
            options={TIMEZONES}
            value={timezone}
            onChange={e => setTimezone(e.target.value)}
          />
        </div>
      </div>

      {submitError && <AlertBanner variant="error">{submitError}</AlertBanner>}

      <form onSubmit={handleSubmit} className="space-y-4">
        {draftItems.map(item => (
          <div
            key={item.medicine_id}
            className={`rounded-2xl border p-4 transition ${
              item.include
                ? 'border-teal-200 bg-teal-50/25 dark:border-teal-900 dark:bg-teal-950/15'
                : 'border-slate-200 bg-slate-50/60 opacity-80 dark:border-slate-800 dark:bg-slate-900/40'
            }`}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <label className="flex items-start gap-2.5 text-sm font-bold text-slate-900 dark:text-white">
                <input
                  type="checkbox"
                  checked={item.include}
                  onChange={e =>
                    updateItem(item.medicine_id, cur => ({ ...cur, include: e.target.checked }))
                  }
                  className="mt-1 h-4 w-4 rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                />
                <span>
                  {item.medicine_name}{' '}
                  {item.strength && <span className="font-medium text-slate-500">{item.strength}</span>}
                </span>
              </label>
              <div className="flex flex-wrap gap-1.5">
                {item.frequency && <Badge status="Verified">{item.frequency}</Badge>}
                {item.food_instructions && <Badge status="prescription_extracted">{item.food_instructions}</Badge>}
                {item.duration && <Badge status="Manual">{item.duration}</Badge>}
              </div>
            </div>

            {item.already_has_reminders && (
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
                <span>
                  Existing reminder times saved: <strong>{item.existing_times.join(', ')}</strong>
                </span>
                <label className="flex items-center gap-1.5 font-semibold">
                  <input
                    type="checkbox"
                    checked={item.replace_existing}
                    onChange={e =>
                      updateItem(item.medicine_id, cur => ({
                        ...cur,
                        replace_existing: e.target.checked,
                        include: e.target.checked ? true : cur.include,
                      }))
                    }
                    className="h-3.5 w-3.5 rounded border-amber-400 text-teal-700"
                  />
                  Update &amp; replace existing schedule
                </label>
              </div>
            )}

            {item.include && (
              <div className="mt-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs font-semibold text-slate-700 dark:text-slate-300">
                    Daily dose slots ({item.slots.length})
                    {item.food_instructions ? ` · Take ${item.food_instructions.toLowerCase()}` : ''}
                  </p>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => fillSuggestedTimesForItem(item)}
                      className="text-xs font-semibold text-teal-700 hover:underline dark:text-teal-400"
                    >
                      Fill typical times
                    </button>
                    {item.slots.length < 6 && (
                      <button
                        type="button"
                        onClick={() =>
                          updateItem(item.medicine_id, cur => ({
                            ...cur,
                            slots: [...cur.slots, { label: `Dose ${cur.slots.length + 1}`, time: '' }],
                          }))
                        }
                        className="inline-flex items-center gap-1 text-xs font-semibold text-slate-600 hover:text-teal-700 dark:text-slate-300"
                      >
                        <Plus size={12} /> Add slot
                      </button>
                    )}
                  </div>
                </div>

                <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
                  {item.slots.map((slot, sIdx) => (
                    <div
                      key={`${item.medicine_id}_slot_${sIdx}`}
                      className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-3 py-2 dark:border-slate-700 dark:bg-slate-900"
                    >
                      <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
                        {slot.label}
                      </span>
                      <div className="flex items-center gap-1">
                        <input
                          type="time"
                          required
                          aria-label={`${item.medicine_name} ${slot.label} time`}
                          value={slot.time}
                          onChange={e =>
                            updateItem(item.medicine_id, cur => ({
                              ...cur,
                              slots: cur.slots.map((sl, i) =>
                                i === sIdx ? { ...sl, time: e.target.value } : sl
                              ),
                            }))
                          }
                          className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-semibold tabular-nums dark:border-slate-700 dark:bg-slate-800"
                        />
                        {item.slots.length > 1 && (
                          <button
                            type="button"
                            aria-label={t('reminders.removeDoseSlot')}
                            onClick={() =>
                              updateItem(item.medicine_id, cur => ({
                                ...cur,
                                slots: cur.slots.filter((_, i) => i !== sIdx),
                              }))
                            }
                            className="p-1 text-slate-400 hover:text-rose-600"
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <Field
                    label={t('reminders.fieldStartDate')}
                    type="date"
                    required
                    value={item.start_date}
                    helper={
                      item.start_date_source === 'confirmed_prescription'
                        ? 'From confirmed prescription date'
                        : 'Select prescription start date'
                    }
                    onChange={e =>
                      updateItem(item.medicine_id, cur => ({ ...cur, start_date: e.target.value }))
                    }
                  />
                  <Field
                    label={t('reminders.fieldEndDateOptional')}
                    type="date"
                    value={item.end_date}
                    helper={
                      item.duration_days
                        ? `Calculated from confirmed duration (${item.duration_days} days)`
                        : 'Duration not specified — set end date or leave blank if ongoing'
                    }
                    onChange={e =>
                      updateItem(item.medicine_id, cur => ({ ...cur, end_date: e.target.value }))
                    }
                  />
                </div>

                {item.notes && (
                  <p className="flex items-start gap-1.5 text-[11px] text-slate-500">
                    <Info size={13} className="mt-0.5 shrink-0 text-slate-400" />
                    {item.notes}
                  </p>
                )}
              </div>
            )}
          </div>
        ))}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
          {onSkip ? (
            <Button variant="ghost" onClick={onSkip} disabled={saving}>
              Skip for now
            </Button>
          ) : (
            <span className="flex items-center gap-1.5 text-xs text-slate-500">
              <ShieldCheck size={14} className="text-teal-600" />
              Doses only count as Taken when explicitly logged by you.
            </span>
          )}
          <Button type="submit" loading={saving}>
            <Calendar size={15} />
            Confirm &amp; Create Reminders
          </Button>
        </div>
      </form>
    </Card>
  )
}
