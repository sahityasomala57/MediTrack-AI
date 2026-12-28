import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  UploadCloud,
  FileText,
  Image as ImageIcon,
  X,
  Plus,
  Trash2,
  ShieldCheck,
  AlertTriangle,
  CheckCircle2,
  Sparkles,
  History,
  Eye,
  RefreshCw,
  BellRing,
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
  Spinner,
  TextareaField,
} from '../components/ui'
import { PrescriptionReminderPlanner } from '../components/medication/PrescriptionReminderPlanner'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { buildSampleExtraction } from '../data/sample'
import { prescriptionService } from '../services/api'
import {
  ALLOWED_PRESCRIPTION_EXTENSIONS,
  ALLOWED_PRESCRIPTION_TYPES,
  MAX_PRESCRIPTION_SIZE_BYTES,
} from '../lib/constants'
import { addDays, createId, formatDate, formatFileSize, getLocalDateStr } from '../lib/utils'

const STEPS = [
  { id: 1, label: 'Upload Document' },
  { id: 2, label: 'OCR Processing' },
  { id: 3, label: 'Review & Confirm' },
  { id: 4, label: 'Confirmed' },
]

function isValidPrescriptionFile(file) {
  const lowerName = (file.name || '').toLowerCase()
  const extOk = ALLOWED_PRESCRIPTION_EXTENSIONS.some(ext => lowerName.endsWith(ext))
  const mimeOk = ALLOWED_PRESCRIPTION_TYPES.includes(file.type)
  return mimeOk || extOk
}

const STAGE_LABELS = {
  uploading: 'Uploading...',
  preparing_document: 'Preparing document...',
  extracting_text: 'Reading prescription...',
  identifying_medicine_details: 'Identifying medicines...',
  preparing_review: 'Extracting instructions...',
  completed: 'Ready for review',
}

const PROGRESS_STAGES = [
  { key: 'uploading', label: 'Uploading' },
  { key: 'preparing_document', label: 'Preparing document' },
  { key: 'extracting_text', label: 'Reading prescription' },
  { key: 'identifying_medicine_details', label: 'Identifying medicines' },
  { key: 'preparing_review', label: 'Extracting instructions' },
  { key: 'completed', label: 'Ready for review' },
]

const DURATION_PARSE_RE = /(?:(?:for|x)\s*)?(\d+)\s*(day|days|wk|wks|week|weeks|mo|month|months)\b/i

function isPositiveDoseValue(value) {
  const cleaned = String(value || '').trim().toLowerCase()
  return Boolean(cleaned && !['0', 'none', 'nil', '-', 'no', 'false'].includes(cleaned))
}

function parseRegimenSlotPreview(pattern) {
  const clean = String(pattern || '').replace(/\s+/g, '')
  const match4 = clean.match(/^((?:1\/2|[01]))-((?:1\/2|[01]))-((?:1\/2|[01]))-((?:1\/2|[01]))$/)
  const match3 = clean.match(/^((?:1\/2|[01]))-((?:1\/2|[01]))-((?:1\/2|[01]))$/)
  if (!match4 && !match3) return null
  const [, m, a, e, b = '0'] = match4 || match3
  const active = []
  if (m !== '0') active.push('morning')
  if (a !== '0') active.push('afternoon')
  if (e !== '0') active.push('evening')
  if (b !== '0') active.push('bedtime')
  let freq = clean
  const hasHalf = [m, a, e, b].includes('1/2')
  if (hasHalf && active.length > 0) freq = `Half dose in ${active.join(' and ')}`
  else if (active.length === 1) freq = `Once daily (${active[0][0].toUpperCase()}${active[0].slice(1)})`
  else if (active.length === 2 && m !== '0' && e !== '0') freq = 'Twice daily (Morning and evening)'
  else if (active.length === 3 && b === '0') freq = 'Three times daily (Morning, afternoon and evening)'
  else if (active.length > 1) freq = active.map(s => s[0].toUpperCase() + s.slice(1)).join(' and ')
  return { morning_dose: m, afternoon_dose: a, evening_dose: e, bedtime_dose: b, frequency: freq }
}

function resolveReminderPreviewSlots(med, slotTimes) {
  const slots = []
  const addSlot = (key, label) => {
    const entry = `${label} (${slotTimes[key]})`
    if (!slots.includes(entry)) slots.push(entry)
  }

  const pat = parseRegimenSlotPreview(med.frequency_pattern || med.frequency)
  if (pat) {
    if (pat.morning_dose !== '0') addSlot('morning', 'Morning')
    if (pat.afternoon_dose !== '0') addSlot('afternoon', 'Afternoon')
    if (pat.evening_dose !== '0') addSlot('evening', 'Evening')
    if (pat.bedtime_dose !== '0') addSlot('bedtime', 'Bedtime')
  } else {
    const fLow = String(med.frequency || '').trim().toLowerCase()
    if (fLow && !fLow.includes('as needed') && !/\bprn\b/.test(fLow)) {
      if (
        ['four times', '4 times', '4x daily', '4x a day', 'every 6 hour', 'every 6 hr'].some(k => fLow.includes(k)) ||
        /\bqid\b/.test(fLow)
      ) {
        addSlot('morning', 'Morning')
        addSlot('afternoon', 'Afternoon')
        addSlot('evening', 'Evening')
        addSlot('bedtime', 'Bedtime')
      } else if (
        ['three times', '3 times', '3x daily', '3x a day', 'thrice', 'every 8 hour', 'every 8 hr'].some(k => fLow.includes(k)) ||
        /\b(tds|tid)\b/.test(fLow)
      ) {
        addSlot('morning', 'Morning')
        addSlot('afternoon', 'Afternoon')
        addSlot('evening', 'Evening')
      } else if (
        ['twice', '2 times', '2x daily', '2x a day', 'every 12 hour', 'every 12 hr'].some(k => fLow.includes(k)) ||
        /\b(bd|bid)\b/.test(fLow)
      ) {
        addSlot('morning', 'Morning')
        addSlot('evening', 'Evening')
      } else if (
        [
          'once daily',
          'once a day',
          '1x daily',
          '1x a day',
          'every 24 hour',
          'every day',
          'every morning',
          'every afternoon',
          'every evening',
          'every night',
        ].some(k => fLow.includes(k)) ||
        /\b(od|qd|daily)\b/.test(fLow)
      ) {
        if (fLow.includes('afternoon') || fLow.includes('midday') || fLow.includes('noon')) {
          addSlot('afternoon', 'Afternoon')
        } else if (fLow.includes('evening')) {
          addSlot('evening', 'Evening')
        } else if (fLow.includes('bedtime') || fLow.includes('night')) {
          addSlot('bedtime', 'Bedtime')
        } else {
          addSlot('morning', 'Morning')
        }
      } else if (fLow.includes('bedtime') || fLow.includes('at night') || /\bhs\b/.test(fLow)) {
        addSlot('bedtime', 'Bedtime')
      }
    }
  }

  if (isPositiveDoseValue(med.morning_dose)) addSlot('morning', 'Morning')
  if (isPositiveDoseValue(med.afternoon_dose)) addSlot('afternoon', 'Afternoon')
  if (isPositiveDoseValue(med.evening_dose)) addSlot('evening', 'Evening')
  if (isPositiveDoseValue(med.bedtime_dose)) addSlot('bedtime', 'Bedtime')

  const hasValidDuration = Boolean(med.end_date || DURATION_PARSE_RE.test(String(med.duration || '')))
  return { slots, hasValidDuration, ready: slots.length > 0 && hasValidDuration }
}

function mapBackendPrescriptionToDrafts(rx, { preferOriginal = false } = {}) {
  const reviewedMeds = !preferOriginal ? rx.reviewed_extraction?.medicines : null
  if (Array.isArray(reviewedMeds) && reviewedMeds.length > 0) {
    return reviewedMeds.map(m => ({
      id: createId('draft'),
      item_id: m.item_id || undefined,
      isManual: false,
      originalValues: null,
      sourceTexts: {},
      editedFields: {},
      name: m.name || '',
      generic_name: m.generic_name || '',
      medicine_form: m.medicine_form || '',
      strength: m.strength || '',
      dose_per_administration: m.dose_per_administration || '',
      frequency_pattern: m.frequency_pattern || '',
      frequency: m.frequency || '',
      morning_dose: m.morning_dose || '',
      afternoon_dose: m.afternoon_dose || '',
      evening_dose: m.evening_dose || '',
      bedtime_dose: m.bedtime_dose || '',
      duration: m.duration || '',
      start_date: m.start_date || '',
      end_date: m.end_date || '',
      food_instructions: m.food_instructions || '',
      additional_instructions: m.additional_instructions || '',
      dosage_instructions: m.dosage_instructions || '',
      route_of_administration: m.route_of_administration || '',
      notes: m.notes || '',
      warnings: {},
    }))
  }

  const extractedMeds = rx.original_extraction?.medicines || []
  if (extractedMeds.length === 0) {
    // Do not fabricate a fake blank medicine row when nothing was reliably extracted
    return []
  }

  return extractedMeds.map(item => {
    const warnings = {}
    const sourceTexts = {}
    const conflictFields = Array.isArray(item.conflict_fields) ? item.conflict_fields : []
    const check = (fieldObj, key, label, { warnIfMissing = false } = {}) => {
      if (!fieldObj) return ''
      if (fieldObj.source_text) sourceTexts[key] = fieldObj.source_text
      const val = fieldObj.value || ''
      if (!val && !warnIfMissing) return ''
      const hasConflict = conflictFields.includes(key) || (key === 'name' && conflictFields.includes('medicine_name'))
      if (hasConflict) {
        warnings[key] = `Multiple OCR models disagreed on ${label.toLowerCase()} — compare against original document.`
      } else if (!val) {
        warnings[key] = `Missing information — verify ${label.toLowerCase()} against original document.`
      } else if (fieldObj.review_status === 'needs_review') {
        warnings[key] = `Needs review — verify ${label.toLowerCase()} against original document.`
      }
      return val
    }
    const vals = {
      name: check(item.medicine_name, 'name', 'Medicine name', { warnIfMissing: true }),
      generic_name: item.generic_name?.value || '',
      medicine_form: check(item.medicine_form, 'medicine_form', 'Form'),
      strength: check(item.strength, 'strength', 'Dosage strength', { warnIfMissing: true }),
      dose_per_administration: check(item.dose_per_administration, 'dose_per_administration', 'Dose per administration'),
      frequency_pattern: check(item.frequency_pattern, 'frequency_pattern', 'Schedule pattern'),
      frequency: check(item.frequency, 'frequency', 'Frequency', { warnIfMissing: true }),
      morning_dose: item.morning_dose?.value || '',
      afternoon_dose: item.afternoon_dose?.value || '',
      evening_dose: item.evening_dose?.value || '',
      bedtime_dose: item.bedtime_dose?.value || '',
      duration: check(item.duration, 'duration', 'Duration', { warnIfMissing: true }),
      start_date: item.start_date?.value || rx.prescription_date || '',
      end_date: item.end_date?.value || '',
      food_instructions: check(item.food_instructions, 'food_instructions', 'Food instructions'),
      additional_instructions: item.additional_instructions?.value || '',
      dosage_instructions: check(item.dosage_instructions, 'dosage_instructions', 'Dosage instructions'),
      route_of_administration: item.route_of_administration?.value || '',
      notes: '',
    }
    return {
      id: createId('draft'),
      isManual: false,
      originalValues: vals,
      sourceTexts,
      conflictFields,
      editedFields: {},
      ...vals,
      warnings,
    }
  })
}

function makeBlankLiveDraft() {
  return {
    id: createId('draft'),
    isManual: true,
    originalValues: null,
    sourceTexts: {},
    conflictFields: [],
    editedFields: {},
    name: '',
    generic_name: '',
    medicine_form: '',
    strength: '',
    dose_per_administration: '',
    frequency_pattern: '',
    frequency: '',
    morning_dose: '',
    afternoon_dose: '',
    evening_dose: '',
    bedtime_dose: '',
    duration: '',
    start_date: '',
    end_date: '',
    food_instructions: '',
    additional_instructions: '',
    dosage_instructions: '',
    route_of_administration: '',
    notes: '',
    warnings: {},
  }
}

export default function Upload() {
  const { profile, isDemo, isLive } = useAuth()
  const {
    prescriptions,
    activeTimezone,
    refreshLiveData,
    createRemindersFromPrescription,
    saveDemoPrescription,
  } = useAppData()
  const { notify } = useToast()

  const [tab, setTab] = useState('upload')
  const [step, setStep] = useState(1)
  const { t } = useTranslation()
  const [file, setFile] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [fileError, setFileError] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [progress, setProgress] = useState(0)
  const [processingStage, setProcessingStage] = useState('uploading')
  const [statusMessage, setStatusMessage] = useState('')
  const [dragging, setDragging] = useState(false)

  // Active live prescription record
  const [activeRx, setActiveRx] = useState(null)
  const [authPreviewUrl, setAuthPreviewUrl] = useState('')
  const [authPreviewType, setAuthPreviewType] = useState('')
  const [previewLoading, setPreviewLoading] = useState(false)

  // Review state
  const [prescribingDoctor, setPrescribingDoctor] = useState('')
  const [prescriptionDate, setPrescriptionDate] = useState('')
  const [rxNotes, setRxNotes] = useState('')
  const [draftMeds, setDraftMeds] = useState([])
  const [attested, setAttested] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [rerunningOcr, setRerunningOcr] = useState(false)
  const [confirmedResult, setConfirmedResult] = useState(null)

  // History modals
  const [viewingRx, setViewingRx] = useState(null)
  const [deletingRx, setDeletingRx] = useState(null)
  const [modalPreviewUrl, setModalPreviewUrl] = useState('')
  const [modalPreviewType, setModalPreviewType] = useState('')
  const [modalPreviewLoading, setModalPreviewLoading] = useState(false)

  useEffect(() => {
    if (!file) {
      setPreviewUrl('')
      return undefined
    }
    const url = URL.createObjectURL(file)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  useEffect(() => () => {
    if (authPreviewUrl) URL.revokeObjectURL(authPreviewUrl)
  }, [authPreviewUrl])

  useEffect(() => () => {
    if (modalPreviewUrl) URL.revokeObjectURL(modalPreviewUrl)
  }, [modalPreviewUrl])

  const loadAuthenticatedPreview = async (rxId, target = 'active') => {
    if (!isLive || !rxId) return
    if (target === 'active') setPreviewLoading(true)
    else setModalPreviewLoading(true)
    try {
      const { blob, contentType } = await prescriptionService.fetchDocumentBlob(rxId)
      const url = URL.createObjectURL(blob)
      if (target === 'active') {
        if (authPreviewUrl) URL.revokeObjectURL(authPreviewUrl)
        setAuthPreviewUrl(url)
        setAuthPreviewType(contentType)
      } else {
        if (modalPreviewUrl) URL.revokeObjectURL(modalPreviewUrl)
        setModalPreviewUrl(url)
        setModalPreviewType(contentType)
      }
    } catch (err) {
      notify({ title: 'Document preview failed', message: err.message, type: 'error' })
    } finally {
      if (target === 'active') setPreviewLoading(false)
      else setModalPreviewLoading(false)
    }
  }

  const resetWorkflow = () => {
    setStep(1)
    setFile(null)
    setActiveRx(null)
    if (authPreviewUrl) URL.revokeObjectURL(authPreviewUrl)
    setAuthPreviewUrl('')
    setAuthPreviewType('')
    setFileError('')
    setUploadError('')
    setProgress(0)
    setStatusMessage('')
    setPrescribingDoctor('')
    setPrescriptionDate('')
    setRxNotes('')
    setDraftMeds([])
    setAttested(false)
    setConfirmedResult(null)
  }

  const openPrescriptionForReview = rx => {
    setActiveRx(rx)
    setTab('upload')
    setPrescriptionDate(rx.prescription_date || rx.original_extraction?.prescription_date?.value || '')
    setPrescribingDoctor(rx.reviewed_extraction?.prescribing_doctor || rx.original_extraction?.prescribing_doctor?.value || '')
    setRxNotes(rx.reviewed_extraction?.notes || '')
    setDraftMeds(mapBackendPrescriptionToDrafts(rx))
    setAttested(false)
    setUploadError('')
    setStep(3)
    loadAuthenticatedPreview(rx.id, 'active')
  }

  const pickFile = candidate => {
    if (!candidate) return
    setUploadError('')
    if (!isValidPrescriptionFile(candidate)) {
      setFileError('Unsupported file type. Choose a PDF, JPG, or PNG file.')
      setFile(null)
      return
    }
    if (candidate.size > MAX_PRESCRIPTION_SIZE_BYTES) {
      setFileError(`File too large (${formatFileSize(candidate.size)}). Max size is 10 MB.`)
      setFile(null)
      return
    }
    setFileError('')
    setFile(candidate)
    setStep(1)
  }

  const pollUntilOcrFinishes = async initialRx => {
    let current = initialRx
    const startedAt = Date.now()
    while (current.processing_status === 'processing' || current.processing_status === 'uploaded') {
      if (Date.now() - startedAt > 180000) {
        throw new Error('Document extraction is still running. Please check Prescription History in a moment.')
      }
      const stageKey = current.processing_stage || 'extracting_text'
      setProcessingStage(stageKey)
      setStatusMessage(STAGE_LABELS[stageKey] || 'Reading prescription...')
      await new Promise(resolve => setTimeout(resolve, 900))
      current = await prescriptionService.getPrescription(current.id)
    }
    setProcessingStage('completed')
    return current
  }

  const handleUploadAndOcr = async () => {
    if (!file) return
    setUploadError('')
    setProgress(0)
    setProcessingStage('uploading')
    setStep(2)

    if (isLive) {
      try {
        setStatusMessage(STAGE_LABELS.uploading)
        const initialRx = await prescriptionService.uploadPrescription(file, {
          asyncOcr: true,
          onUploadProgress: pct => setProgress(pct),
        })
        setProgress(100)
        setProcessingStage(initialRx.processing_stage || 'preparing_document')
        setStatusMessage(STAGE_LABELS[initialRx.processing_stage] || STAGE_LABELS.preparing_document)
        const finishedRx = await pollUntilOcrFinishes(initialRx)
        setProcessingStage('completed')
        setStatusMessage(STAGE_LABELS.completed)
        await refreshLiveData()
        openPrescriptionForReview(finishedRx)
        notify({
          title: 'Prescription ready for review',
          message: finishedRx.error_message
            ? `Notice: ${finishedRx.error_message}`
            : 'Verify every extracted field carefully before confirming.',
          type: finishedRx.processing_status === 'failed' ? 'warning' : 'success',
        })
      } catch (err) {
        setUploadError(err.message || 'Prescription upload failed.')
        setStep(1)
      }
      return
    }

    // Demo Mode only (explicit placeholder)
    setStatusMessage('Preparing isolated demo extraction (file is NOT read by OCR)...')
    setTimeout(() => setProgress(50), 180)
    setTimeout(() => setProgress(100), 480)
    setTimeout(() => {
      const sample = buildSampleExtraction(file.name)
      setPrescribingDoctor(sample.doctorName)
      setPrescriptionDate(sample.prescriptionDate)
      setRxNotes(sample.notes)
      setDraftMeds(
        sample.medicines.map(m => {
          const vals = {
            name: m.name,
            generic_name: m.genericName || '',
            strength: m.dosage || '',
            dosage_instructions: m.instructions || '',
            frequency: m.frequency || '',
            duration: m.end ? `${m.start} to ${m.end}` : '',
            route_of_administration: 'Oral',
            notes: '',
          }
          return {
            id: m.id,
            isManual: false,
            originalValues: vals,
            editedFields: {},
            ...vals,
            warnings: m.warnings || {},
          }
        })
      )
      setAttested(false)
      setStep(3)
    }, 760)
  }

  const handleRerunOcr = async () => {
    if (!isLive || !activeRx?.id) return
    setRerunningOcr(true)
    try {
      const initial = await prescriptionService.rerunOcr(activeRx.id, { asyncOcr: true })
      const updated = await pollUntilOcrFinishes(initial)
      setActiveRx(updated)
      setPrescriptionDate(updated.original_extraction?.prescription_date?.value || updated.prescription_date || '')
      setPrescribingDoctor(updated.original_extraction?.prescribing_doctor?.value || updated.reviewed_extraction?.prescribing_doctor || '')
      setDraftMeds(mapBackendPrescriptionToDrafts(updated, { preferOriginal: true }))
      setAttested(false)
      await refreshLiveData()
      notify({ title: 'Text extraction refreshed', type: 'info' })
    } catch (err) {
      notify({ title: 'Re-extraction failed', message: err.message, type: 'error' })
    } finally {
      setRerunningOcr(false)
    }
  }

  const updateDraft = (id, key, value) => {
    setDraftMeds(prev =>
      prev.map(m => {
        if (m.id !== id) return m
        const warnings = { ...(m.warnings || {}) }
        if (key in warnings) delete warnings[key]
        const editedFields = { ...(m.editedFields || {}) }
        if (m.originalValues) {
          editedFields[key] = value !== (m.originalValues[key] || '')
        } else {
          editedFields[key] = Boolean(String(value || '').trim())
        }
        const next = { ...m, [key]: value, warnings, editedFields }
        if (key === 'frequency_pattern') {
          const parsedPat = parseRegimenSlotPreview(value)
          if (parsedPat) {
            next.morning_dose = parsedPat.morning_dose
            next.afternoon_dose = parsedPat.afternoon_dose
            next.evening_dose = parsedPat.evening_dose
            next.frequency = parsedPat.frequency
            delete warnings.frequency
          }
        }
        return next
      })
    )
  }

  const confirmFieldsForMed = id => {
    setDraftMeds(prev =>
      prev.map(m => {
        if (m.id !== id) return m
        if (!m.name.trim()) {
          return { ...m, warnings: { name: 'Medicine name is required before marking reviewed.' } }
        }
        return { ...m, warnings: {} }
      })
    )
  }

  const remainingWarnings = draftMeds.reduce((sum, m) => sum + Object.keys(m.warnings || {}).length, 0)
  const hasBlankName = draftMeds.some(m => !m.name.trim())
  const canConfirm = draftMeds.length > 0 && !hasBlankName && remainingWarnings === 0 && attested

  const handleConfirm = async e => {
    e.preventDefault()
    if (!canConfirm) return
    setSubmitting(true)
    setUploadError('')

    if (isLive && activeRx?.id) {
      try {
        // Step 1: Save user-reviewed corrections via PUT /prescriptions/{id}/review
        await prescriptionService.reviewPrescription(activeRx.id, {
          prescription_date: prescriptionDate || null,
          prescribing_doctor: prescribingDoctor.trim() || null,
          notes: rxNotes.trim() || null,
          medicines: draftMeds.map(m => ({
            ...(m.item_id ? { item_id: m.item_id } : {}),
            name: m.name.trim(),
            generic_name: m.generic_name.trim() || null,
            medicine_form: m.medicine_form.trim() || null,
            strength: m.strength.trim() || null,
            dose_per_administration: m.dose_per_administration.trim() || null,
            dosage_instructions: m.dosage_instructions.trim() || null,
            food_instructions: m.food_instructions.trim() || null,
            additional_instructions: m.additional_instructions.trim() || null,
            frequency_pattern: m.frequency_pattern.trim() || null,
            frequency: m.frequency.trim() || null,
            morning_dose: m.morning_dose.trim() || null,
            afternoon_dose: m.afternoon_dose.trim() || null,
            evening_dose: m.evening_dose.trim() || null,
            bedtime_dose: m.bedtime_dose.trim() || null,
            duration: m.duration.trim() || null,
            start_date: m.start_date || null,
            end_date: m.end_date || null,
            route_of_administration: m.route_of_administration.trim() || null,
            notes: m.notes.trim() || null,
          })),
        })

        // Step 2: Explicit confirmation + add medicines & auto-create configured slot reminders
        const confirmed = await prescriptionService.confirmPrescription(activeRx.id, {
          add_to_medicines: true,
          acknowledged_safety_disclaimer: true,
          auto_create_reminders: true,
          timezone: activeTimezone,
          start_date: prescriptionDate || undefined,
        })
        await refreshLiveData()
        setConfirmedResult(confirmed)
        setStep(4)
        const remCount = confirmed.created_reminder_ids?.length || 0
        notify({
          title: 'Prescription confirmed',
          message:
            remCount > 0
              ? `${confirmed.created_medicine_ids?.length || 0} medicine(s) saved and ${remCount} reminder(s) scheduled using your configured slot times.`
              : `${confirmed.created_medicine_ids?.length || 0} medicine(s) saved.`,
          type: 'success',
        })
      } catch (err) {
        setUploadError(err.message || 'Could not confirm prescription.')
      } finally {
        setSubmitting(false)
      }
      return
    }

    // Demo Mode save
    const saved = saveDemoPrescription({
      fileMeta: file ? { name: file.name, type: file.type || 'file', size: file.size } : { name: 'demo.txt', type: 'manual', size: 0 },
      clinicName: 'Demo Clinic',
      doctorName: prescribingDoctor,
      prescriptionDate: prescriptionDate || getLocalDateStr(),
      notes: rxNotes,
      medicinesList: draftMeds.map(m => ({
        name: m.name,
        genericName: m.generic_name,
        dosage: m.strength || 'Verify dosage',
        frequency: m.frequency || 'Once daily',
        times: ['09:00'],
        start: prescriptionDate || getLocalDateStr(),
        end: addDays(prescriptionDate || getLocalDateStr(), 7),
        instructions: m.dosage_instructions,
        notes: m.notes,
      })),
    })
    setConfirmedResult({
      original_filename: saved.prescription.fileName,
      created_medicine_ids: saved.medicines.map(m => m.id),
      medicines: saved.medicines,
    })
    setSubmitting(false)
    setStep(4)
  }

  const isLocalPdf = file && (file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf'))
  const activePreviewSrc = isLive ? authPreviewUrl : previewUrl
  const activeIsPdf = isLive ? authPreviewType.includes('pdf') : isLocalPdf

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('upload.title')}
        subtitle={t('upload.subtitle')}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
        actions={
          <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900">
            <button
              type="button"
              onClick={() => setTab('upload')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                tab === 'upload' ? 'bg-teal-700 text-white' : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              <UploadCloud size={14} />
              {t('upload.title')}
            </button>
            <button
              type="button"
              onClick={() => setTab('history')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                tab === 'history' ? 'bg-teal-700 text-white' : 'text-slate-600 dark:text-slate-300'
              }`}
            >
              <History size={14} />
              History ({prescriptions.length})
            </button>
          </div>
        }
      />

      {tab === 'history' ? (
        prescriptions.length === 0 ? (
          <EmptyState
            icon={FileText}
            title={t('upload.noPrescriptions')}
            description={t('upload.supportedFormats')}
            action={<Button onClick={() => setTab('upload')}>{t('upload.uploadBtn')}</Button>}
          />
        ) : (
          <Card className="overflow-hidden p-0">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-400">
                  <tr>
                    <th className="px-5 py-3.5">{t('upload.colDocument')}</th>
                    <th className="px-5 py-3.5">{t('upload.prescriptionDate')}</th>
                    <th className="px-5 py-3.5">{t('upload.colOcrStatus')}</th>
                    <th className="px-5 py-3.5">{t('upload.colVerification')}</th>
                    <th className="px-5 py-3.5">{t('upload.colAddedMeds')}</th>
                    <th className="px-5 py-3.5 text-right">{t('upload.colActions')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {prescriptions.map(rx => {
                    const name = isLive ? rx.original_filename : rx.fileName
                    const size = isLive ? rx.file_size_bytes : rx.fileSize
                    const rxDate = isLive ? rx.prescription_date || rx.uploaded_at : rx.prescriptionDate
                    const procStatus = isLive ? rx.processing_status : 'processed'
                    const verStatus = isLive ? rx.verification_status : rx.status
                    const medCount = isLive ? rx.created_medicine_ids?.length || 0 : rx.medicineIds?.length || 0

                    return (
                      <tr key={rx.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-900/40">
                        <td className="px-5 py-4">
                          <div className="flex items-center gap-2.5">
                            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300">
                              <FileText size={16} />
                            </span>
                            <div>
                              <p className="font-semibold text-slate-900 dark:text-white">{name}</p>
                              <p className="text-xs text-slate-500">{formatFileSize(size)}</p>
                            </div>
                          </div>
                        </td>
                        <td className="px-5 py-4 text-xs text-slate-600 dark:text-slate-300">{formatDate(rxDate)}</td>
                        <td className="px-5 py-4"><Badge status={procStatus} dot /></td>
                        <td className="px-5 py-4"><Badge status={verStatus} dot /></td>
                        <td className="px-5 py-4 font-semibold tabular-nums">{medCount}</td>
                        <td className="px-5 py-4">
                          <div className="flex justify-end gap-2">
                            {isLive && (
                              <Button
                                size="sm"
                                variant={verStatus === 'confirmed' ? 'secondary' : 'primary'}
                                onClick={() => openPrescriptionForReview(rx)}
                              >
                                {verStatus === 'confirmed' ? 'Edit' : 'Review'}
                              </Button>
                            )}
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                setViewingRx(rx)
                                if (isLive) loadAuthenticatedPreview(rx.id, 'modal')
                              }}
                            >
                              <Eye size={14} />
                              View
                            </Button>
                            {isLive && (
                              <Button
                                size="sm"
                                variant="ghost"
                                aria-label={`Delete ${name}`}
                                className="text-slate-400 hover:!text-rose-600"
                                onClick={() => setDeletingRx(rx)}
                              >
                                <Trash2 size={14} />
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        )
      ) : (
        <div className="space-y-6">
          {/* Stepper */}
          <div className="card py-4">
            <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {STEPS.map(item => {
                const done = step > item.id
                const active = step === item.id
                return (
                  <li key={item.id} className="flex items-center gap-2.5">
                    <span
                      className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                        done
                          ? 'bg-emerald-600 text-white'
                          : active
                            ? 'bg-teal-700 text-white ring-4 ring-teal-100 dark:ring-teal-950'
                            : 'bg-slate-100 text-slate-500 dark:bg-slate-800 dark:text-slate-400'
                      }`}
                    >
                      {done ? <CheckCircle2 size={14} /> : item.id}
                    </span>
                    <span className={`text-xs font-semibold sm:text-sm ${active || done ? 'text-slate-900 dark:text-white' : 'text-slate-400'}`}>
                      {item.label}
                    </span>
                  </li>
                )
              })}
            </ol>
          </div>

          {isDemo && (
            <AlertBanner variant="warning" title="Demo Mode — Sample Preview">
              Clicking &quot;Load Demo Extraction&quot; loads sample fields for preview only and does not analyze your file.
            </AlertBanner>
          )}

          {uploadError && <AlertBanner variant="error">{uploadError}</AlertBanner>}

          {/* STEP 1 */}
          {step === 1 && (
            <Card className="space-y-6">
              <div
                onDragOver={e => {
                  e.preventDefault()
                  setDragging(true)
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={e => {
                  e.preventDefault()
                  setDragging(false)
                  pickFile(e.dataTransfer.files[0])
                }}
                className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-12 text-center transition ${
                  dragging
                    ? 'border-teal-600 bg-teal-50/70 dark:bg-teal-950/40'
                    : 'border-slate-300 bg-slate-50/50 hover:border-teal-400 dark:border-slate-700 dark:bg-slate-900/40'
                }`}
              >
                <div className="mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-teal-50 text-teal-700 dark:bg-teal-950/70 dark:text-teal-300">
                  <UploadCloud size={28} />
                </div>
                <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                  Drag &amp; drop your prescription document
                </h2>
                <p className="mt-1 text-sm text-slate-500">PDF, JPG, or PNG · Maximum 10 MB</p>
                <label className="btn btn-light mt-5 cursor-pointer">
                  Browse files
                  <input
                    type="file"
                    className="sr-only"
                    accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
                    onChange={e => pickFile(e.target.files[0])}
                  />
                </label>
              </div>

              {fileError && <AlertBanner variant="error">{fileError}</AlertBanner>}

              {file && (
                <div className="grid gap-5 lg:grid-cols-[1fr_320px]">
                  <div className="overflow-hidden rounded-2xl border border-slate-200 bg-slate-100 dark:border-slate-800 dark:bg-slate-900">
                    <div className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2.5 text-xs dark:border-slate-800 dark:bg-slate-950">
                      <span className="flex items-center gap-1.5 font-semibold">
                        {isLocalPdf ? <FileText size={14} /> : <ImageIcon size={14} />}
                        Local Preview
                      </span>
                      <button
                        type="button"
                        onClick={() => setFile(null)}
                        className="inline-flex items-center gap-1 text-slate-500 hover:text-rose-600"
                      >
                        <X size={13} />
                        Remove
                      </button>
                    </div>
                    <div className="flex max-h-[360px] min-h-[220px] items-center justify-center overflow-auto p-3">
                      {isLocalPdf ? (
                        <iframe src={previewUrl} title="PDF preview" className="h-[320px] w-full rounded-xl bg-white" />
                      ) : (
                        <img src={previewUrl} alt={file.name} className="max-h-[330px] rounded-xl object-contain" />
                      )}
                    </div>
                  </div>
                  <div className="flex flex-col justify-between rounded-2xl border border-slate-200 bg-slate-50/70 p-5 dark:border-slate-800 dark:bg-slate-900/50">
                    <dl className="space-y-2.5 text-xs">
                      <div><dt className="text-slate-500">File</dt><dd className="mt-0.5 break-all font-semibold text-slate-900 dark:text-white">{file.name}</dd></div>
                      <div><dt className="text-slate-500">Size</dt><dd className="mt-0.5 font-medium">{formatFileSize(file.size)}</dd></div>
                      <div><dt className="text-slate-500">Type</dt><dd className="mt-0.5 font-medium">{file.type || 'Detected by extension'}</dd></div>
                    </dl>
                    <Button className="mt-6 w-full" size="lg" onClick={handleUploadAndOcr}>
                      <Sparkles size={16} />
                      {isLive ? 'Upload & Run OCR' : 'Load Demo Extraction'}
                    </Button>
                  </div>
                </div>
              )}
            </Card>
          )}

          {/* STEP 2 */}
          {step === 2 && (
            <Card className="mx-auto max-w-lg space-y-5 py-8">
              <div className="flex flex-col items-center gap-3 text-center">
                <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-teal-50 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300">
                  <Sparkles size={26} className="animate-pulse" />
                </div>
                <h2 className="font-display text-xl font-bold text-slate-900 dark:text-white">
                  {progress < 100 ? 'Uploading Prescription' : 'Analyzing Prescription'}
                </h2>
                <p className="text-sm font-medium text-slate-700 dark:text-slate-200">{statusMessage}</p>
              </div>
              <ol className="space-y-2 rounded-2xl border border-slate-200 bg-slate-50/70 p-4 text-left text-xs dark:border-slate-800 dark:bg-slate-900/50">
                {PROGRESS_STAGES.map((st, idx) => {
                  const activeIdx = PROGRESS_STAGES.findIndex(x => x.key === processingStage)
                  const done = activeIdx > idx || processingStage === 'completed'
                  const current = activeIdx === idx && processingStage !== 'completed'
                  return (
                    <li key={st.key} className="flex items-center gap-2.5">
                      {done ? (
                        <CheckCircle2 size={15} className="shrink-0 text-emerald-600" />
                      ) : current ? (
                        <Spinner size={14} />
                      ) : (
                        <span className="h-3.5 w-3.5 shrink-0 rounded-full border border-slate-300 dark:border-slate-700" />
                      )}
                      <span className={done ? 'font-semibold text-emerald-700 dark:text-emerald-300' : current ? 'font-bold text-slate-900 dark:text-white' : 'text-slate-400'}>
                        {st.label}
                      </span>
                    </li>
                  )
                })}
              </ol>
            </Card>
          )}

          {/* STEP 3 */}
          {step === 3 && (
            <form onSubmit={handleConfirm} className="grid gap-6 xl:grid-cols-[360px_1fr]">
              <div className="space-y-4">
                <Card className="space-y-3 xl:sticky xl:top-24">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-sm font-bold text-slate-900 dark:text-white">{t('upload.originalDocument')}</h2>
                    <button type="button" onClick={resetWorkflow} className="text-xs font-semibold text-teal-700 hover:underline dark:text-teal-400">
                      {t('common.reset')}
                    </button>
                  </div>
                  {previewLoading ? (
                    <div className="flex h-64 items-center justify-center gap-2 text-xs text-slate-500">
                      <Spinner size={18} /> {t('common.loading')}
                    </div>
                  ) : activePreviewSrc ? (
                    activeIsPdf ? (
                      <iframe src={activePreviewSrc} title={t('upload.rxDocTitle')} className="h-80 w-full rounded-xl border border-slate-200 bg-white" />
                    ) : (
                      <img src={activePreviewSrc} alt={t('upload.rxDocTitle')} className="max-h-96 w-full rounded-xl border border-slate-200 object-contain" />
                    )
                  ) : (
                    <div className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-xs text-slate-500">
                      Document preview unavailable.
                    </div>
                  )}

                  {isLive && activeRx && (
                    <div className="space-y-2 border-t border-slate-100 pt-3 dark:border-slate-800">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge status={activeRx.processing_status} dot />
                        <Badge status={activeRx.verification_status} dot />
                        {activeRx.ocr_pages?.map(p => (
                          <span
                            key={p.page_number}
                            className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                          >
                            P{p.page_number}: {p.method}
                          </span>
                        ))}
                      </div>
                      <Button size="sm" variant="secondary" loading={rerunningOcr} onClick={handleRerunOcr} className="w-full">
                        <RefreshCw size={13} />
                        Rerun OCR
                      </Button>
                      {activeRx.error_message && (
                        <AlertBanner variant="warning" title={t('upload.ocrNoticeTitle')}>
                          {activeRx.error_message}
                        </AlertBanner>
                      )}
                      {(() => {
                        const extraWarnings = (activeRx.original_extraction?.warnings || []).filter(
                          w => w && w !== activeRx.error_message
                        )
                        return extraWarnings.length > 0 ? (
                          <AlertBanner variant="warning" title={t('upload.extractionWarnings')}>
                            <ul className="list-inside list-disc space-y-0.5 text-xs">
                              {extraWarnings.map((w, i) => <li key={i}>{w}</li>)}
                            </ul>
                          </AlertBanner>
                        ) : null
                      })()}
                      {activeRx.ocr_text && (
                        <details
                          open={draftMeds.length === 0 || activeRx.processing_status === 'failed'}
                          className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-700 dark:bg-slate-900"
                        >
                          <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-200">
                            View raw OCR text ({activeRx.page_count} page{activeRx.page_count === 1 ? '' : 's'})
                          </summary>
                          <pre className="thin-scroll mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-slate-600 dark:text-slate-300">
                            {activeRx.ocr_text}
                          </pre>
                        </details>
                      )}
                      {activeRx.ocr_pages?.some(p => Array.isArray(p.diagnostics) && p.diagnostics.length > 0) && (
                        <details className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-700 dark:bg-slate-900">
                          <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-200">
                            Model routing &amp; alternate OCR candidates
                          </summary>
                          <ul className="thin-scroll mt-2 max-h-48 space-y-1.5 overflow-auto text-[11px] text-slate-600 dark:text-slate-300">
                            {activeRx.ocr_pages.flatMap(p =>
                              (p.diagnostics || []).map((d, i) => (
                                <li key={`${p.page_number}-${i}`} className="rounded-lg border border-slate-200/80 bg-white px-2 py-1 dark:border-slate-700 dark:bg-slate-950">
                                  <span className="font-semibold">P{p.page_number} L{d.line_index}</span> · {d.model_used?.split('/').pop()} ({d.routing_reason}) · {d.text}
                                  {d.alternate_text ? (
                                    <span className="block text-[10px] text-amber-700 dark:text-amber-300">
                                      Alt ({d.alternate_model?.split('/').pop()}): {d.alternate_text}
                                    </span>
                                  ) : null}
                                </li>
                              ))
                            )}
                          </ul>
                        </details>
                      )}
                    </div>
                  )}
                </Card>
              </div>

              <div className="space-y-5">
                <Card className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                      Review Prescription Details
                    </h2>
                    {remainingWarnings > 0 ? (
                      <Badge status="needs_review" dot>{t('upload.needsVerification')} ({remainingWarnings})</Badge>
                    ) : (
                      <Badge status="Verified" dot>{t('upload.readyToConfirm')}</Badge>
                    )}
                  </div>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field
                      label={t('upload.doctorName')}
                      value={prescribingDoctor}
                      placeholder="e.g., Dr. Kavita Nair"
                      onChange={e => setPrescribingDoctor(e.target.value)}
                    />
                    <Field
                      label={t('upload.prescriptionDate')}
                      type="date"
                      value={prescriptionDate}
                      onChange={e => setPrescriptionDate(e.target.value)}
                    />
                  </div>
                  <TextareaField
                    label={t('upload.notesOptional')}
                    value={rxNotes}
                    onChange={e => setRxNotes(e.target.value)}
                  />
                </Card>

                <div className="space-y-4">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                      Medicines ({draftMeds.length})
                    </h2>
                    <Button size="sm" variant="secondary" onClick={() => setDraftMeds(prev => [...prev, makeBlankLiveDraft()])}>
                      <Plus size={14} />
                      Add medicine manually
                    </Button>
                  </div>

                  {draftMeds.length === 0 ? (
                    <Card className="space-y-3 border-amber-200 bg-amber-50/40 text-center py-8 dark:border-amber-800 dark:bg-amber-950/20">
                      <AlertTriangle size={24} className="mx-auto text-amber-600 dark:text-amber-400" />
                      <div className="space-y-1">
                        <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                          {activeRx?.ocr_pages?.some(p => p.method === 'manual_review_required')
                            ? 'Manual entry required for scanned image'
                            : 'No medicines could be reliably parsed'}
                        </h3>
                        <p className="mx-auto max-w-lg text-xs text-slate-600 dark:text-slate-300">
                          {activeRx?.ocr_pages?.some(p => p.method === 'manual_review_required')
                            ? 'Automatic scanned-image OCR is disabled on this low-memory deployment to keep the service reliable. Please enter each medicine from the prescription preview on the left, or upload a digital PDF with selectable text.'
                            : 'The document could not be automatically structured into medicine rows (unreadable handwriting, layout braces, or missing labels). Compare the original prescription preview and raw OCR text on the left, then enter each verified medicine manually.'}
                        </p>
                      </div>
                      <div className="flex flex-wrap justify-center gap-2 pt-1">
                        <Button size="sm" onClick={() => setDraftMeds([makeBlankLiveDraft()])}>
                          <Plus size={14} />
                          Add medicine manually
                        </Button>
                        {isLive && activeRx?.id && (
                          <Button size="sm" variant="secondary" loading={rerunningOcr} onClick={handleRerunOcr}>
                            <RefreshCw size={13} />
                            Rerun OCR
                          </Button>
                        )}
                      </div>
                    </Card>
                  ) : null}

                  {draftMeds.map((med, idx) => {
                    const warnings = med.warnings || {}
                    const sourceTexts = med.sourceTexts || {}
                    const hasWarn = Object.keys(warnings).length > 0
                    const editedCount = Object.values(med.editedFields || {}).filter(Boolean).length
                    const fieldHint = key => {
                      const baseStatus = med.editedFields?.[key]
                        ? 'Manually corrected'
                        : med.originalValues?.[key]
                          ? 'OCR extracted'
                          : ''
                      const rawSrc = sourceTexts[key]
                      if (warnings[key] && rawSrc && rawSrc !== med[key]) {
                        return `${baseStatus ? `${baseStatus} · ` : ''}OCR read: "${rawSrc}"`
                      }
                      return baseStatus || (rawSrc ? `OCR read: "${rawSrc}"` : undefined)
                    }
                    return (
                      <Card key={med.id} className={`space-y-5 ${hasWarn ? '!border-amber-300 dark:!border-amber-700' : ''}`}>
                        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3 dark:border-slate-800">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-slate-100 text-xs font-bold dark:bg-slate-800">{idx + 1}</span>
                            <h3 className="text-sm font-bold text-slate-900 dark:text-white">{med.name || 'New medicine'}</h3>
                            {med.isManual ? (
                              <Badge status="Manual">{t('upload.manualEntry')}</Badge>
                            ) : (
                              <Badge status="Prescription">{t('upload.ocrExtracted')}</Badge>
                            )}
                            {editedCount > 0 && !med.isManual && (
                              <Badge status="reviewed">{editedCount} {t('status.reviewed')}</Badge>
                            )}
                            {hasWarn && <Badge status="needs_review" dot>{t('upload.needsVerification')}</Badge>}
                          </div>
                          <div className="flex items-center gap-2">
                            {hasWarn && (
                              <Button size="sm" variant="secondary" onClick={() => confirmFieldsForMed(med.id)}>
                                <CheckCircle2 size={13} />
                                {t('status.reviewed')}
                              </Button>
                            )}
                            <button
                              type="button"
                              onClick={() => setDraftMeds(p => p.filter(i => i.id !== med.id))}
                              className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                              aria-label={t('upload.removeMedicine')}
                            >
                              <Trash2 size={15} />
                            </button>
                          </div>
                        </div>

                        <div className="space-y-2">
                          <p className="text-xs font-bold uppercase tracking-wider text-slate-500">{t('upload.medicineDetails')}</p>
                          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                            <Field label={t('medicines.fieldName')} required value={med.name} warning={warnings.name} helper={fieldHint('name')} onChange={e => updateDraft(med.id, 'name', e.target.value)} />
                            <Field label={t('medicines.fieldStrength')} value={med.strength} warning={warnings.strength} helper={fieldHint('strength')} placeholder="e.g., 400 mg, 500 mg" onChange={e => updateDraft(med.id, 'strength', e.target.value)} />
                            <Field label={t('medicines.fieldForm')} value={med.medicine_form} warning={warnings.medicine_form} helper={fieldHint('medicine_form')} placeholder="Tablet, Capsule, Syrup" onChange={e => updateDraft(med.id, 'medicine_form', e.target.value)} />
                            <Field label={t('medicines.fieldDosePerAdmin')} value={med.dose_per_administration} warning={warnings.dose_per_administration} helper={fieldHint('dose_per_administration')} placeholder="e.g., 1 tablet, 2 teaspoons" onChange={e => updateDraft(med.id, 'dose_per_administration', e.target.value)} />
                          </div>
                          <div className="grid gap-4 sm:grid-cols-2">
                            <Field label={t('medicines.fieldGeneric')} value={med.generic_name} helper={fieldHint('generic_name')} onChange={e => updateDraft(med.id, 'generic_name', e.target.value)} />
                            <Field label={t('upload.fieldRoute')} value={med.route_of_administration} helper={fieldHint('route_of_administration')} placeholder="e.g., Oral" onChange={e => updateDraft(med.id, 'route_of_administration', e.target.value)} />
                          </div>
                        </div>

                        <div className="space-y-2 border-t border-slate-100 pt-4 dark:border-slate-800">
                          <p className="text-xs font-bold uppercase tracking-wider text-slate-500">{t('upload.sectionSchedule')}</p>
                          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
                            <Field label={t('upload.fieldPattern')} value={med.frequency_pattern} warning={warnings.frequency_pattern} helper={fieldHint('frequency_pattern')} placeholder="e.g., 1-0-1, 0-1-0" onChange={e => updateDraft(med.id, 'frequency_pattern', e.target.value)} />
                            <div className="lg:col-span-2">
                              <Field label={t('medicines.fieldFrequency')} value={med.frequency} warning={warnings.frequency} helper={fieldHint('frequency')} placeholder="e.g., Twice daily" onChange={e => updateDraft(med.id, 'frequency', e.target.value)} />
                            </div>
                            <Field label={t('upload.fieldMorningDose')} value={med.morning_dose} placeholder="0 / 1 / 1/2" onChange={e => updateDraft(med.id, 'morning_dose', e.target.value)} />
                            <Field label={t('upload.fieldAfternoonDose')} value={med.afternoon_dose} placeholder="0 / 1 / 1/2" onChange={e => updateDraft(med.id, 'afternoon_dose', e.target.value)} />
                          </div>
                          <div className="grid gap-4 sm:grid-cols-3">
                            <Field label={t('upload.fieldEveningDose')} value={med.evening_dose} placeholder="0 / 1 / 1/2" onChange={e => updateDraft(med.id, 'evening_dose', e.target.value)} />
                            <Field label={t('upload.fieldBedtimeDose')} value={med.bedtime_dose} placeholder="0 / 1 / 1/2" onChange={e => updateDraft(med.id, 'bedtime_dose', e.target.value)} />
                          </div>
                        </div>

                        <div className="space-y-2 border-t border-slate-100 pt-4 dark:border-slate-800">
                          <p className="text-xs font-bold uppercase tracking-wider text-slate-500">{t('upload.sectionTreatment')}</p>
                          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                            <Field label={t('medicines.durationLabel')} value={med.duration} warning={warnings.duration} helper={fieldHint('duration')} placeholder="e.g., 5 days, 3 months" onChange={e => updateDraft(med.id, 'duration', e.target.value)} />
                            <Field label={t('medicines.fieldStart')} type="date" value={med.start_date} onChange={e => updateDraft(med.id, 'start_date', e.target.value)} />
                            <Field label={t('medicines.fieldEnd')} type="date" value={med.end_date} onChange={e => updateDraft(med.id, 'end_date', e.target.value)} />
                          </div>
                          <div className="grid gap-4 sm:grid-cols-2">
                            <Field label={t('medicines.fieldFood')} value={med.food_instructions} warning={warnings.food_instructions} helper={fieldHint('food_instructions')} placeholder="e.g., After food, 30 mins before food" onChange={e => updateDraft(med.id, 'food_instructions', e.target.value)} />
                            <Field label={t('upload.fieldAdditionalInstructions')} value={med.additional_instructions} helper={fieldHint('additional_instructions')} placeholder="e.g., At bedtime, Massage gently" onChange={e => updateDraft(med.id, 'additional_instructions', e.target.value)} />
                          </div>
                          <div className="grid gap-4 sm:grid-cols-2">
                            <Field
                              label={t('upload.fieldFullDosageInstructions')}
                              value={med.dosage_instructions}
                              warning={warnings.dosage_instructions}
                              helper={fieldHint('dosage_instructions')}
                              placeholder={t('upload.exactInstructionsPlaceholder')}
                              onChange={e => updateDraft(med.id, 'dosage_instructions', e.target.value)}
                            />
                            <Field
                              label={t('upload.notesOptional')}
                              value={med.notes}
                              helper={fieldHint('notes')}
                              onChange={e => updateDraft(med.id, 'notes', e.target.value)}
                            />
                          </div>
                        </div>
                      </Card>
                    )
                  })}
                </div>

                <Card className="space-y-4 border-teal-200 bg-teal-50/40 dark:border-teal-900 dark:bg-teal-950/20">
                  {remainingWarnings > 0 && (
                    <div className="flex items-start gap-2 text-xs font-medium text-amber-800 dark:text-amber-300">
                      <AlertTriangle size={15} className="mt-0.5 shrink-0" />
                      <span>Please edit or mark reviewed all {remainingWarnings} amber-highlighted field(s) before confirming.</span>
                    </div>
                  )}
                  <div className="space-y-2 rounded-xl border border-slate-200 bg-white/80 p-3.5 text-xs dark:border-slate-700 dark:bg-slate-900/60">
                    <p className="font-semibold text-slate-900 dark:text-white">
                      Scheduled Reminder Times Preview
                    </p>
                    <p className="text-slate-600 dark:text-slate-300">
                      Uses your configured slot times in Profile &amp; Settings ({profile?.reminderTimes?.morning || '08:00'} Morning · {profile?.reminderTimes?.afternoon || '13:00'} Afternoon · {profile?.reminderTimes?.evening || '20:00'} Evening · {profile?.reminderTimes?.bedtime || '22:00'} Bedtime). Medicines missing a clear frequency or duration/end date will not auto-create reminders.
                    </p>
                    {draftMeds.length > 0 && (
                      <ul className="space-y-1 pt-1">
                        {draftMeds.map(med => {
                          const slotTimes = profile?.reminderTimes || {
                            morning: '08:00',
                            afternoon: '13:00',
                            evening: '20:00',
                            bedtime: '22:00',
                          }
                          const { slots, ready } = resolveReminderPreviewSlots(med, slotTimes)
                          return (
                            <li key={med.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5 dark:bg-slate-800/70">
                              <span className="font-medium text-slate-800 dark:text-slate-100">{med.name || 'Unnamed medicine'}</span>
                              {ready ? (
                                <span className="text-teal-700 dark:text-teal-300">
                                  {slots.join(', ')} · {med.end_date ? `until ${med.end_date}` : med.duration}
                                </span>
                              ) : (
                                <span className="text-amber-700 dark:text-amber-300">
                                  {slots.length === 0 ? 'Needs frequency' : 'Needs duration / end date'}
                                </span>
                              )}
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </div>
                  <label className="flex items-start gap-3 text-sm text-slate-800 dark:text-slate-200">
                    <input
                      type="checkbox"
                      checked={attested}
                      onChange={e => setAttested(e.target.checked)}
                      className="mt-1 h-4 w-4 rounded border-slate-300 text-teal-700 focus:ring-teal-600"
                    />
                    <span>
                      {t('upload.safetyCheckbox')}
                    </span>
                  </label>
                  <div className="flex flex-wrap justify-end gap-2.5">
                    <Button variant="secondary" onClick={resetWorkflow} disabled={submitting}>{t('common.cancel')}</Button>
                    <Button type="submit" size="lg" loading={submitting} disabled={!canConfirm}>
                      <ShieldCheck size={16} />
                      {t('upload.confirmAddBtn')} ({draftMeds.length})
                    </Button>
                  </div>
                </Card>
              </div>
            </form>
          )}

          {/* STEP 4 */}
          {step === 4 && confirmedResult && (
            <div className="mx-auto max-w-4xl space-y-6">
              <Card className="space-y-4 py-6 text-center">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600 dark:bg-emerald-950/60 dark:text-emerald-300">
                  <CheckCircle2 size={26} />
                </div>
                <div>
                  <h2 className="font-display text-2xl font-bold text-slate-900 dark:text-white">
                    Prescription Confirmed
                  </h2>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
                    {confirmedResult.created_medicine_ids?.length || 0} confirmed medicine(s) saved from{' '}
                    <strong>{confirmedResult.original_filename}</strong>
                    {(confirmedResult.created_reminder_ids?.length || 0) > 0
                      ? ` and ${confirmedResult.created_reminder_ids.length} automatic reminder(s) scheduled using your configured slot times.`
                      : '.'}
                  </p>
                </div>
                {Array.isArray(confirmedResult.skipped_reminder_medicines) &&
                  confirmedResult.skipped_reminder_medicines.length > 0 && (
                    <AlertBanner variant="warning" title={t('upload.missingScheduleTitle')}>
                      No recurring reminders were auto-created for the following medicine(s) because required
                      schedule information was unclear or missing. Complete the custom schedule below or edit the
                      medicine details:
                      <ul className="mt-1.5 list-inside list-disc text-xs">
                        {confirmedResult.skipped_reminder_medicines.map((item, idx) => (
                          <li key={idx}>
                            <strong>{typeof item === 'string' ? item : item?.name || 'Medicine'}</strong>
                            {item?.reason ? ` — ${item.reason}` : ''}
                          </li>
                        ))}
                      </ul>
                    </AlertBanner>
                  )}
                <div className="flex flex-wrap justify-center gap-3">
                  <Link to="/reminders" className="btn btn-light">
                    <BellRing size={16} />
                    {t('nav.reminders')}
                  </Link>
                  <Link to="/medicines" className="btn btn-light">{t('upload.viewMyMedicines')}</Link>
                  <Button variant="ghost" onClick={resetWorkflow}>{t('upload.uploadAnother')}</Button>
                </div>
              </Card>

              {isLive && confirmedResult.id && (confirmedResult.created_medicine_ids?.length || 0) > 0 && (
                <PrescriptionReminderPlanner
                  prescriptionId={confirmedResult.id}
                  defaultTimezone={activeTimezone}
                  onCreateReminders={createRemindersFromPrescription}
                  onSkip={() => setConfirmedResult(prev => ({ ...prev, skippedPlanner: true }))}
                />
              )}
            </div>
          )}
        </div>
      )}

      {/* History details & authenticated preview modal */}
      <Modal
        open={Boolean(viewingRx)}
        onClose={() => {
          setViewingRx(null)
          if (modalPreviewUrl) URL.revokeObjectURL(modalPreviewUrl)
          setModalPreviewUrl('')
        }}
        title={viewingRx ? (isLive ? viewingRx.original_filename : viewingRx.fileName) : ''}
        subtitle={viewingRx && isLive ? `${formatFileSize(viewingRx.file_size_bytes)} · ${viewingRx.page_count} page(s)` : ''}
        maxWidth="max-w-2xl"
      >
        {viewingRx && (
          <div className="space-y-4 text-sm">
            {isLive && (
              <>
                <div className="flex flex-wrap gap-2">
                  <Badge status={viewingRx.processing_status} dot />
                  <Badge status={viewingRx.verification_status} dot />
                </div>
                {modalPreviewLoading ? (
                  <div className="flex h-48 items-center justify-center gap-2 text-xs text-slate-500">
                    <Spinner size={18} /> Fetching secure document...
                  </div>
                ) : modalPreviewUrl ? (
                  modalPreviewType.includes('pdf') ? (
                    <iframe src={modalPreviewUrl} title={t('upload.storedPrescription')} className="h-80 w-full rounded-xl border border-slate-200 bg-white" />
                  ) : (
                    <img src={modalPreviewUrl} alt={viewingRx.original_filename} className="max-h-80 w-full rounded-xl border border-slate-200 object-contain" />
                  )
                ) : null}
                {viewingRx.reviewed_extraction?.medicines?.length > 0 && (
                  <div>
                    <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{t('upload.reviewedMedicines')}</p>
                    <ul className="space-y-2">
                      {viewingRx.reviewed_extraction.medicines.map((m, i) => (
                        <li key={i} className="rounded-xl border border-slate-200 px-3.5 py-2.5 text-xs dark:border-slate-700">
                          <strong>{m.name}</strong> {m.strength || ''} · {m.frequency || '—'} {m.duration ? `· ${m.duration}` : ''}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </>
            )}
            {!isLive && (
              <p className="text-xs text-slate-600 dark:text-slate-300">
                Demo sample prescription record ({viewingRx.clinicName} · {viewingRx.doctorName}).
              </p>
            )}
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deletingRx)}
        onClose={() => setDeletingRx(null)}
        onConfirm={async () => {
          if (!deletingRx) return
          try {
            await prescriptionService.deletePrescription(deletingRx.id)
            await refreshLiveData()
            notify({ title: 'Prescription deleted', type: 'info' })
          } catch (err) {
            notify({ title: 'Delete failed', message: err.message, type: 'error' })
          } finally {
            setDeletingRx(null)
          }
        }}
        title={t('upload.deleteRxTitle')}
        message={t('medicines.deleteMsg')}
        confirmLabel={t('common.delete')}
      />
    </div>
  )
}
