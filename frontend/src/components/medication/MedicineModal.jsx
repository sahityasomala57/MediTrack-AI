import { useEffect, useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { AlertBanner, Modal, Button, Field, SelectField, TextareaField } from '../ui'
import { COMMON_INSTRUCTIONS, FREQUENCY_PRESETS, MEDICINE_FORMS } from '../../lib/constants'
import { addDays, getLocalDateStr } from '../../lib/utils'
import { useTranslation } from '../../i18n/I18nContext'

function getEmptyForm(isLive) {
  const today = getLocalDateStr()
  return {
    name: '',
    genericName: '',
    category: '',
    dosage: '',
    dosePerAdmin: '',
    form: 'Tablet',
    frequencyPattern: '',
    frequency: 'Once daily',
    duration: '',
    times: ['09:00'],
    start: isLive ? '' : today,
    end: isLive ? '' : addDays(today, 30),
    instructions: '',
    foodInstructions: '',
    additionalInstructions: '',
    stockQuantity: 0,
    stockUnit: 'tablets',
    lowStockThreshold: 5,
    expiryDate: '',
    doctorName: '',
    notes: '',
    status: 'Active',
  }
}

export function MedicineModal({ open, onClose, initialMedicine = null, onSave, isLive = false }) {
  const { t } = useTranslation()
  const isEditing = Boolean(initialMedicine)
  const [form, setForm] = useState(() => getEmptyForm(isLive))
  const [errors, setErrors] = useState({})
  const [saving, setSaving] = useState(false)
  const [submitError, setSubmitError] = useState('')

  useEffect(() => {
    if (!open) return
    setErrors({})
    setSubmitError('')
    if (initialMedicine) {
      setForm({
        name: initialMedicine.name || '',
        genericName: initialMedicine.generic_name ?? initialMedicine.genericName ?? '',
        category: initialMedicine.category || '',
        dosage: initialMedicine.dosage_strength ?? initialMedicine.dosage ?? '',
        dosePerAdmin: initialMedicine.dose_per_administration ?? initialMedicine.dosePerAdmin ?? '',
        form: initialMedicine.medicine_form ?? initialMedicine.form ?? 'Tablet',
        frequencyPattern: initialMedicine.frequency_pattern ?? initialMedicine.frequencyPattern ?? '',
        frequency: initialMedicine.frequency || 'Once daily',
        duration: initialMedicine.duration || '',
        times: initialMedicine.times?.length ? [...initialMedicine.times] : ['09:00'],
        start: initialMedicine.start_date ?? initialMedicine.start ?? '',
        end: initialMedicine.end_date ?? initialMedicine.end ?? '',
        instructions: initialMedicine.dosage_instructions ?? initialMedicine.instructions ?? '',
        foodInstructions: initialMedicine.food_instructions ?? initialMedicine.foodInstructions ?? '',
        additionalInstructions: initialMedicine.additional_instructions ?? initialMedicine.additionalInstructions ?? '',
        stockQuantity: initialMedicine.stock_quantity ?? initialMedicine.stockQuantity ?? 0,
        stockUnit: initialMedicine.stock_unit ?? initialMedicine.stockUnit ?? 'tablets',
        lowStockThreshold: initialMedicine.low_stock_threshold ?? initialMedicine.lowStockThreshold ?? 5,
        expiryDate: initialMedicine.expiry_date ?? initialMedicine.expiryDate ?? '',
        doctorName: initialMedicine.doctorName || '',
        notes: initialMedicine.notes || '',
        status: initialMedicine.status || 'Active',
      })
    } else {
      setForm(getEmptyForm(isLive))
    }
  }, [open, initialMedicine, isLive])

  const updateField = (key, value) => {
    setForm(prev => ({ ...prev, [key]: value }))
    setErrors(prev => ({ ...prev, [key]: '' }))
  }

  const handleFrequencyChange = nextFreq => {
    const preset = FREQUENCY_PRESETS.find(f => f.value === nextFreq)
    setForm(prev => ({
      ...prev,
      frequency: nextFreq,
      times: preset && nextFreq !== 'Custom' ? [...preset.defaultTimes] : prev.times,
    }))
  }

  const handleSubmit = async e => {
    e.preventDefault()
    setSubmitError('')
    const nextErrors = {}
    if (!form.name.trim()) nextErrors.name = 'Medicine name is required.'
    if (!isLive && !form.dosage.trim()) nextErrors.dosage = 'Dosage strength is required.'
    if (form.start && form.end && form.end < form.start) {
      nextErrors.end = 'End date cannot be earlier than start date.'
    }
    if (Number(form.stockQuantity) < 0) nextErrors.stockQuantity = 'Stock cannot be negative.'
    if (Number(form.lowStockThreshold) < 0) nextErrors.lowStockThreshold = 'Threshold cannot be negative.'

    let cleanTimes = form.times
    if (!isLive) {
      cleanTimes = [...new Set(form.times.filter(Boolean))].sort()
      if (cleanTimes.length === 0) nextErrors.times = 'Add at least one reminder time.'
    }

    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors)
      return
    }

    setSaving(true)
    try {
      await onSave({ ...form, times: cleanTimes })
      onClose()
    } catch (err) {
      setSubmitError(err.message || 'Could not save medicine.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={isEditing ? `Edit ${initialMedicine.name}` : 'Add Medicine'}
      subtitle={
        isLive
          ? 'Saved as a personal entry. Set reminder times separately in Reminders.'
          : 'Demo medicines are labeled Unverified until confirmed against a prescription.'
      }
      maxWidth="max-w-2xl"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button type="submit" form="medicine-modal-form" loading={saving}>
            {isEditing ? 'Save Changes' : 'Add Medicine'}
          </Button>
        </>
      }
    >
      <form id="medicine-modal-form" onSubmit={handleSubmit} className="space-y-4">
        {submitError && <AlertBanner variant="error">{submitError}</AlertBanner>}

        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label={t('medicines.fieldName')}
            name="name"
            required
            placeholder="e.g., Metformin"
            value={form.name}
            error={errors.name}
            onChange={e => updateField('name', e.target.value)}
          />
          <Field
            label={`${t('medicines.fieldGeneric')} (${t('common.optional')})`}
            name="genericName"
            placeholder="e.g., Metformin Hydrochloride"
            value={form.genericName}
            onChange={e => updateField('genericName', e.target.value)}
          />
          <Field
            label={t('medicines.fieldStrength')}
            name="dosage"
            required={!isLive}
            placeholder="e.g., 500 mg, 400 mg"
            value={form.dosage}
            error={errors.dosage}
            onChange={e => updateField('dosage', e.target.value)}
          />
          <Field
            label={`${t('medicines.fieldDosePerAdmin')} (${t('common.optional')})`}
            name="dosePerAdmin"
            placeholder="e.g., 1 tablet, 2 teaspoons"
            value={form.dosePerAdmin}
            onChange={e => updateField('dosePerAdmin', e.target.value)}
          />
          <SelectField
            label={t('medicines.fieldForm')}
            name="form"
            options={MEDICINE_FORMS}
            value={form.form}
            onChange={e => updateField('form', e.target.value)}
          />
          {isLive && (
            <Field
              label={t('common.optional')}
              name="category"
              placeholder="e.g., Supplement, Antibiotic"
              value={form.category}
              onChange={e => updateField('category', e.target.value)}
            />
          )}
          <Field
            label={t('medicines.fieldPattern')}
            name="frequencyPattern"
            placeholder="e.g., 1-0-1, 0-1-0"
            value={form.frequencyPattern}
            onChange={e => updateField('frequencyPattern', e.target.value)}
          />
          <Field
            label={t('medicines.fieldFrequency')}
            name="frequency"
            placeholder="e.g., Twice daily"
            value={form.frequency}
            onChange={e => (isLive ? updateField('frequency', e.target.value) : handleFrequencyChange(e.target.value))}
          />
          <Field
            label={`${t('medicines.fieldFood')} (${t('common.optional')})`}
            name="foodInstructions"
            placeholder="e.g., After food, Before breakfast"
            value={form.foodInstructions}
            onChange={e => updateField('foodInstructions', e.target.value)}
          />
          <Field
            label={isLive ? `${t('medicines.durationLabel')} (${t('common.optional')})` : `${t('upload.doctorName')} (${t('common.optional')})`}
            name={isLive ? 'duration' : 'doctorName'}
            placeholder={isLive ? 'e.g., 7 days, 1 month' : 'e.g., Dr. Kavita Nair'}
            value={isLive ? form.duration : form.doctorName}
            onChange={e => updateField(isLive ? 'duration' : 'doctorName', e.target.value)}
          />
          <Field
            label={t('medicines.fieldStart')}
            name="start"
            type="date"
            value={form.start}
            error={errors.start}
            onChange={e => updateField('start', e.target.value)}
          />
          <Field
            label={t('medicines.fieldEnd')}
            name="end"
            type="date"
            value={form.end}
            error={errors.end}
            onChange={e => updateField('end', e.target.value)}
          />
        </div>

        {isLive ? (
          <div className="grid items-end gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 sm:grid-cols-2 lg:grid-cols-4 dark:border-slate-800 dark:bg-slate-900/50">
            <Field
              label={t('medicines.fieldStock')}
              type="number"
              min="0"
              value={form.stockQuantity}
              error={errors.stockQuantity}
              onChange={e => updateField('stockQuantity', e.target.value)}
            />
            <Field
              label={t('medicines.fieldUnit')}
              value={form.stockUnit}
              placeholder="tablets"
              onChange={e => updateField('stockUnit', e.target.value)}
            />
            <Field
              label={t('medicines.fieldThreshold')}
              type="number"
              min="0"
              value={form.lowStockThreshold}
              error={errors.lowStockThreshold}
              onChange={e => updateField('lowStockThreshold', e.target.value)}
            />
            <Field
              label={t('medicines.fieldExpiry')}
              type="date"
              value={form.expiryDate}
              onChange={e => updateField('expiryDate', e.target.value)}
            />
          </div>
        ) : (
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-900/50">
            <div className="mb-2.5 flex items-center justify-between gap-2">
              <div>
                <p className="text-sm font-semibold text-slate-900 dark:text-white">
                  Reminder times (Demo) <span className="text-rose-500">*</span>
                </p>
              </div>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setForm(p => ({ ...p, times: [...p.times, '12:00'] }))}
              >
                <Plus size={14} />
                Add time
              </Button>
            </div>
            <div className="flex flex-wrap gap-2.5">
              {form.times.map((time, idx) => (
                <div key={idx} className="flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-2.5 py-1.5 dark:border-slate-700 dark:bg-slate-800">
                  <input
                    type="time"
                    value={time}
                    aria-label={`Reminder time ${idx + 1}`}
                    onChange={e =>
                      setForm(p => ({
                        ...p,
                        times: p.times.map((t, i) => (i === idx ? e.target.value : t)),
                      }))
                    }
                    className="bg-transparent text-sm font-semibold tabular-nums focus:outline-none"
                  />
                  {form.times.length > 1 && (
                    <button
                      type="button"
                      aria-label={t('common.removeItem')}
                      onClick={() =>
                        setForm(p => ({
                          ...p,
                          times: p.times.filter((_, i) => i !== idx),
                        }))
                      }
                      className="rounded-md p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
              ))}
            </div>
            {errors.times && <p className="mt-2 text-xs font-medium text-rose-600">{errors.times}</p>}
          </div>
        )}

        <div>
          <Field
            label={t('medicines.fieldInstructions')}
            name="instructions"
            placeholder="e.g., After breakfast with water"
            value={form.instructions}
            onChange={e => updateField('instructions', e.target.value)}
          />
          <div className="mt-2 flex flex-wrap gap-1.5">
            {COMMON_INSTRUCTIONS.map(chip => (
              <button
                key={chip}
                type="button"
                onClick={() => updateField('instructions', chip)}
                className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-600 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
              >
                {chip}
              </button>
            ))}
          </div>
        </div>

        <TextareaField
          label={`${t('medicines.fieldNotes')} (${t('common.optional')})`}
          name="notes"
          placeholder={t('medicines.notesPlaceholder')}
          value={form.notes}
          onChange={e => updateField('notes', e.target.value)}
        />
      </form>
    </Modal>
  )
}
