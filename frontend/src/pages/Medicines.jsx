import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Plus,
  Search,
  Pill,
  Clock,
  ShieldCheck,
  AlertCircle,
  Edit3,
  Trash2,
  Calendar,
  FileUp,
  Package,
  AlertTriangle,
  BellRing,
} from 'lucide-react'
import {
  Badge,
  Button,
  Card,
  CardSkeleton,
  ConfirmDialog,
  EmptyState,
  Modal,
  PageHeader,
} from '../components/ui'
import { MedicineModal } from '../components/medication/MedicineModal'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { useTranslation } from '../i18n/I18nContext'
import { formatDate, getDurationDays, getProgressPercent } from '../lib/utils'

function normalizeMedicine(med, isLive) {
  if (isLive) {
    return {
      raw: med,
      id: med.id,
      name: med.name,
      genericName: med.generic_name || '',
      category: med.category || '',
      dosage: med.dosage_strength || '',
      form: med.medicine_form || med.stock_unit || '',
      dosePerAdmin: med.dose_per_administration || '',
      frequencyPattern: med.frequency_pattern || '',
      additionalInstructions: med.additional_instructions || '',
      instructions: med.dosage_instructions || '',
      foodInstructions: med.food_instructions || '',
      frequency: med.frequency || '',
      duration: med.duration || '',
      start: med.start_date || '',
      end: med.end_date || '',
      stockQuantity: med.stock_quantity ?? 0,
      stockUnit: med.stock_unit || 'tablets',
      lowStockThreshold: med.low_stock_threshold ?? 0,
      expiryDate: med.expiry_date || '',
      isLowStock: Boolean(med.is_low_stock),
      notes: med.notes || '',
      status: med.status || 'Active',
      verified: med.data_source === 'prescription_extracted',
      source: med.data_source === 'prescription_extracted' ? 'prescription' : 'manual',
      times: [],
    }
  }
  return {
    raw: med,
    id: med.id,
    name: med.name,
    genericName: med.genericName || '',
    category: '',
    dosage: med.dosage || '',
    instructions: med.instructions || '',
    foodInstructions: med.foodInstructions || '',
    frequency: med.frequency || '',
    duration: '',
    start: med.start || '',
    end: med.end || '',
    stockQuantity: med.stockQuantity ?? null,
    stockUnit: med.stockUnit || 'tablets',
    lowStockThreshold: med.lowStockThreshold ?? 5,
    expiryDate: med.expiryDate || '',
    isLowStock: false,
    notes: med.notes || '',
    status: med.status === 'Archived' ? 'Discontinued' : med.status || 'Active',
    verified: Boolean(med.verified),
    source: med.source || 'manual',
    times: med.times || [],
  }
}

const STATUS_FILTERS = ['All', 'Active', 'Completed', 'Discontinued']

export default function Medicines() {
  const { isDemo, isLive } = useAuth()
  const { t, translateStatus } = useTranslation()
  const {
    medicines,
    reminders,
    lowStockMedicines,
    expiringMedicines,
    dataLoading,
    addMedicine,
    updateMedicine,
    updateMedicineStatus,
    updateMedicineStock,
    deleteMedicine,
  } = useAppData()

  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('All')
  const [sourceFilter, setSourceFilter] = useState('All')
  const [modalOpen, setModalOpen] = useState(false)
  const [editingMed, setEditingMed] = useState(null)
  const [detailMed, setDetailMed] = useState(null)
  const [deletingMed, setDeletingMed] = useState(null)

  const normalized = useMemo(
    () => medicines.map(m => normalizeMedicine(m, isLive)),
    [medicines, isLive]
  )

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return normalized.filter(m => {
      if (statusFilter !== 'All' && m.status !== statusFilter) return false
      if (sourceFilter === 'prescription' && m.source !== 'prescription') return false
      if (sourceFilter === 'manual' && m.source !== 'manual') return false
      if (!q) return true
      return (
        m.name.toLowerCase().includes(q) ||
        m.genericName.toLowerCase().includes(q) ||
        m.dosage.toLowerCase().includes(q)
      )
    })
  }, [normalized, search, statusFilter, sourceFilter])

  const counts = useMemo(
    () => ({
      All: normalized.length,
      Active: normalized.filter(m => m.status === 'Active').length,
      Completed: normalized.filter(m => m.status === 'Completed').length,
      Discontinued: normalized.filter(m => m.status === 'Discontinued').length,
    }),
    [normalized]
  )

  const handleSave = async formData => {
    if (editingMed) {
      await updateMedicine(editingMed.id, formData)
    } else {
      await addMedicine(formData)
    }
    setEditingMed(null)
  }

  const getReminderTimesForMed = med => {
    if (!isLive) return med.times
    return reminders
      .filter(r => r.medicine_id === med.id && r.is_active)
      .map(r => r.reminder_time)
      .sort()
  }

  if (dataLoading && isLive) {
    return (
      <div className="space-y-4">
        <div className="skeleton h-10 w-64" />
        <div className="grid gap-4 md:grid-cols-2">
          {[1, 2, 3, 4].map(i => <CardSkeleton key={i} lines={4} />)}
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('medicines.title')}
        subtitle={t('medicines.subtitle')}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
        actions={
          <>
            <Link to="/upload" className="btn btn-light">
              <FileUp size={16} />
              {t('medicines.sourcePrescription')}
            </Link>
            <Button
              onClick={() => {
                setEditingMed(null)
                setModalOpen(true)
              }}
            >
              <Plus size={16} />
              {t('medicines.addMedicine')}
            </Button>
          </>
        }
      />

      {/* Live stock & expiry alerts */}
      {isLive && (lowStockMedicines.length > 0 || expiringMedicines.length > 0) && (
        <div className="grid gap-3 sm:grid-cols-2">
          {lowStockMedicines.length > 0 && (
            <div className="flex items-center gap-3 rounded-2xl border border-rose-200 bg-rose-50/70 p-4 text-xs text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100">
              <AlertTriangle size={18} className="shrink-0 text-rose-600" />
              <span>
                <strong>{t('medicines.lowStockAlert', { count: lowStockMedicines.length })}:</strong>{' '}
                {lowStockMedicines.map(m => m.name).join(', ')}
              </span>
            </div>
          )}
          {expiringMedicines.length > 0 && (
            <div className="flex items-center gap-3 rounded-2xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
              <Calendar size={18} className="shrink-0 text-amber-600" />
              <span>
                <strong>{t('medicines.expiringAlert', { count: expiringMedicines.length })}:</strong>{' '}
                {expiringMedicines.map(m => m.name).join(', ')}
              </span>
            </div>
          )}
        </div>
      )}

      {/* Search & Filters */}
      <Card className="p-4">
        <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
          <div className="flex flex-wrap gap-1.5">
            {STATUS_FILTERS.map(tab => (
              <button
                key={tab}
                type="button"
                onClick={() => setStatusFilter(tab)}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  statusFilter === tab
                    ? 'bg-teal-700 text-white shadow-sm'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300'
                }`}
              >
                {tab === 'All' ? t('common.all') : translateStatus(tab)}
                <span className={`rounded-full px-1.5 py-0.5 text-[11px] tabular-nums ${statusFilter === tab ? 'bg-white/20 text-white' : 'bg-white text-slate-600 dark:bg-slate-900 dark:text-slate-300'}`}>
                  {counts[tab]}
                </span>
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative flex-1 sm:w-64">
              <Search size={15} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-slate-400" />
              <input
                type="search"
                value={search}
                onChange={e => setSearch(e.target.value)}
                placeholder={t('medicines.searchPlaceholder')}
                aria-label={t('medicines.searchPlaceholder')}
                className="input !pl-10 py-2 text-xs"
              />
            </div>
            <select
              value={sourceFilter}
              aria-label={t('medicines.filterSource')}
              onChange={e => setSourceFilter(e.target.value)}
              className="input !w-auto py-2 text-xs"
            >
              <option value="All">{t('common.all')}</option>
              <option value="prescription">{t('medicines.sourcePrescription')}</option>
              <option value="manual">{t('medicines.sourceManual')}</option>
            </select>
          </div>
        </div>
      </Card>

      {/* Medicine Grid */}
      {filtered.length === 0 ? (
        <EmptyState
          icon={Pill}
          title={t('medicines.emptyTitle')}
          description={t('medicines.emptyDesc')}
          action={
            normalized.length === 0 ? (
              <Button onClick={() => setModalOpen(true)}>
                <Plus size={15} />
                {t('medicines.addMedicine')}
              </Button>
            ) : (
              <Button
                variant="secondary"
                onClick={() => {
                  setSearch('')
                  setStatusFilter('All')
                  setSourceFilter('All')
                }}
              >
                {t('common.clear')}
              </Button>
            )
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {filtered.map(med => {
            const duration = getDurationDays(med.start, med.end)
            const progress = getProgressPercent(med.start, med.end)
            const times = getReminderTimesForMed(med)

            return (
              <Card key={med.id} hover className="flex flex-col justify-between gap-4">
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-3">
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300">
                        <Pill size={20} />
                      </div>
                      <div>
                        <h2 className="font-display text-base font-bold text-slate-900 dark:text-white">
                          {med.name}
                        </h2>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          {[med.dosage, med.frequency, med.duration].filter(Boolean).join(' · ') || 'No dosage details entered'}
                        </p>
                      </div>
                    </div>
                    <Badge status={med.status} dot />
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    {med.source === 'prescription' ? (
                      <Badge status="prescription_extracted">
                        <ShieldCheck size={12} />
                        Confirmed Prescription
                      </Badge>
                    ) : (
                      <Badge status="user_entered">
                        <AlertCircle size={12} />
                        User Entered
                      </Badge>
                    )}
                    {med.isLowStock && <Badge status="Low Stock" dot />}
                    {med.foodInstructions && (
                      <Badge status="Verified">{med.foodInstructions}</Badge>
                    )}
                  </div>

                  {/* Active reminder times */}
                  <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300">
                    <Clock size={13} className="text-teal-600 dark:text-teal-400" />
                    <span className="font-medium">{t('medicines.remindersLabel')}</span>
                    {times.length > 0 ? (
                      times.map(t => (
                        <span
                          key={t}
                          className="rounded-lg bg-slate-100 px-2 py-0.5 font-semibold tabular-nums text-slate-800 dark:bg-slate-800 dark:text-slate-200"
                        >
                          {t}
                        </span>
                      ))
                    ) : (
                      <Link to="/reminders" className="text-teal-700 underline dark:text-teal-400">
                        Set reminder times
                      </Link>
                    )}
                  </div>

                  {med.instructions && (
                    <p className="text-xs text-slate-600 dark:text-slate-400">{med.instructions}</p>
                  )}

                  {/* Stock & Course Dates */}
                  <div className="space-y-2 rounded-xl bg-slate-50/80 p-3 text-[11px] text-slate-500 dark:bg-slate-900/50 dark:text-slate-400">
                    {(med.start || med.end) && (
                      <>
                        <div className="flex items-center justify-between">
                          <span className="flex items-center gap-1">
                            <Calendar size={12} />
                            {formatDate(med.start)} → {formatDate(med.end)}
                          </span>
                          <span className="font-semibold text-slate-700 dark:text-slate-300">
                            {duration ? `${duration} days` : '—'}
                          </span>
                        </div>
                        {progress !== null && (
                          <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                            <div className="h-full rounded-full bg-teal-600" style={{ width: `${progress}%` }} />
                          </div>
                        )}
                      </>
                    )}
                    {isLive && (
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                        <span className="flex items-center gap-1.5 font-medium text-slate-700 dark:text-slate-300">
                          <Package size={12} />
                          Stock: <strong>{med.stockQuantity} {med.stockUnit}</strong>
                          {med.expiryDate ? ` · Exp ${formatDate(med.expiryDate)}` : ''}
                        </span>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            disabled={med.stockQuantity <= 0}
                            onClick={() => updateMedicineStock(med.id, { quantity_change: -1 })}
                            className="rounded-md border border-slate-300 bg-white px-2 py-0.5 text-xs font-bold text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                          >
                            −1
                          </button>
                          <button
                            type="button"
                            onClick={() => updateMedicineStock(med.id, { quantity_change: 1 })}
                            className="rounded-md border border-slate-300 bg-white px-2 py-0.5 text-xs font-bold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                          >
                            +1
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                  <Button size="sm" variant="secondary" onClick={() => setDetailMed(med)}>
                    Details
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setEditingMed(med.raw)
                      setModalOpen(true)
                    }}
                  >
                    <Edit3 size={14} />
                    Edit
                  </Button>
                  <select
                    aria-label={`Change status for ${med.name}`}
                    value={med.status}
                    onChange={e => updateMedicineStatus(med.id, e.target.value)}
                    className="input !w-auto py-1 text-xs"
                  >
                    <option value="Active">{t('medicines.statusActive')}</option>
                    <option value="Completed">{t('medicines.statusCompleted')}</option>
                    <option value="Discontinued">{t('medicines.statusDiscontinued')}</option>
                  </select>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Delete ${med.name}`}
                    className="ml-auto text-slate-400 hover:!text-rose-600"
                    onClick={() => setDeletingMed(med)}
                  >
                    <Trash2 size={14} />
                  </Button>
                </div>
              </Card>
            )
          })}
        </div>
      )}

      <MedicineModal
        open={modalOpen}
        isLive={isLive}
        onClose={() => {
          setModalOpen(false)
          setEditingMed(null)
        }}
        initialMedicine={editingMed}
        onSave={handleSave}
      />

      <Modal
        open={Boolean(detailMed)}
        onClose={() => setDetailMed(null)}
        title={detailMed?.name || 'Medicine Details'}
        subtitle={detailMed ? `${detailMed.dosage || 'Strength not set'} ${detailMed.category ? `· ${detailMed.category}` : ''}` : ''}
        footer={
          detailMed && (
            <>
              <Link to="/reminders" className="btn btn-light btn-sm">
                <BellRing size={14} />
                Manage Reminders
              </Link>
              <Button
                size="sm"
                onClick={() => {
                  const target = detailMed.raw
                  setDetailMed(null)
                  setEditingMed(target)
                  setModalOpen(true)
                }}
              >
                <Edit3 size={14} />
                Edit Medicine
              </Button>
            </>
          )
        }
      >
        {detailMed && (
          <div className="space-y-4 text-sm">
            <div className="flex flex-wrap gap-2">
              <Badge status={detailMed.status} dot />
              <Badge status={detailMed.source === 'prescription' ? 'prescription_extracted' : 'user_entered'}>
                {detailMed.source === 'prescription' ? 'Confirmed Prescription' : 'User Entered'}
              </Badge>
            </div>
            <dl className="grid grid-cols-2 gap-4 rounded-xl bg-slate-50 p-4 text-xs dark:bg-slate-800/50">
              <div><dt className="text-slate-500">{t('medicines.fieldGeneric')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{detailMed.genericName || '—'}</dd></div>
              <div><dt className="text-slate-500">{t('medicines.frequencyLabel')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{detailMed.frequency || '—'}</dd></div>
              <div><dt className="text-slate-500">{t('medicines.fieldFood')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{detailMed.foodInstructions || '—'}</dd></div>
              <div><dt className="text-slate-500">{t('medicines.durationLabel')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{detailMed.duration || '—'}</dd></div>
              <div><dt className="text-slate-500">{t('medicines.fieldStart')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{formatDate(detailMed.start)}</dd></div>
              <div><dt className="text-slate-500">{t('medicines.fieldEnd')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{formatDate(detailMed.end)}</dd></div>
              {isLive && (
                <>
                  <div><dt className="text-slate-500">{t('medicines.stockLabel')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{detailMed.stockQuantity} {detailMed.stockUnit}</dd></div>
                  <div><dt className="text-slate-500">{t('medicines.expiryLabel')}</dt><dd className="mt-0.5 font-semibold text-slate-900 dark:text-white">{formatDate(detailMed.expiryDate)}</dd></div>
                </>
              )}
            </dl>
            {detailMed.instructions && (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('medicines.instructionsLabel')}</p>
                <p className="mt-1 text-slate-700 dark:text-slate-300">{detailMed.instructions}</p>
              </div>
            )}
            {detailMed.notes && (
              <div>
                <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{t('medicines.fieldNotes')}</p>
                <p className="mt-1 text-slate-700 dark:text-slate-300">{detailMed.notes}</p>
              </div>
            )}
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deletingMed)}
        onClose={() => setDeletingMed(null)}
        onConfirm={async () => {
          if (deletingMed) await deleteMedicine(deletingMed.id)
          setDeletingMed(null)
        }}
        title={`Delete ${deletingMed?.name || 'medicine'}?`}
        message={
          isLive
            ? 'This permanently deletes this medicine record from your account.'
            : 'Removes this medicine from Demo Preview state.'
        }
        confirmLabel="Delete medicine"
      />
    </div>
  )
}
