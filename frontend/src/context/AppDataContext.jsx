import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { STORAGE_KEYS } from '../lib/constants'
import {
  addDays,
  computeAdherence,
  createId,
  formatShortWeekday,
  getCurrentHHMM,
  getLocalDateStr,
  makeDoseSlotKey,
  safeJsonParse,
} from '../lib/utils'
import { buildInitialDemoState } from '../data/sample'
import { useAuth } from './AuthContext'
import { useToast } from './ToastContext'
import { configStatus } from '../lib/supabase'
import {
  assistantService,
  medicationLogService,
  medicineService,
  notificationService,
  prescriptionService,
  reminderService,
  reportService,
} from '../services/api'

const AppDataContext = createContext(null)

function buildEmptyDemoState() {
  return {
    prescriptions: [],
    medicines: [],
    doseLogs: {},
    activity: [],
    chatMessages: [],
  }
}

function loadDemoState() {
  const saved = safeJsonParse(localStorage.getItem(STORAGE_KEYS.DEMO_STATE), null)
  if (saved && Array.isArray(saved.medicines) && saved.doseLogs) return saved
  return buildInitialDemoState()
}

function subtractMinutesHHMM(hhmm, mins) {
  const [h, m] = hhmm.split(':').map(Number)
  const total = Math.max(0, h * 60 + m - mins)
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`
}

export function AppDataProvider({ children }) {
  const { authMode, isAuthenticated, isDemo, isLive, profile, preferences, refreshBackendProfile } = useAuth()
  const { notify } = useToast()

  // Live clock tick so dose statuses update smoothly while open
  const [nowTick, setNowTick] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNowTick(Date.now()), 30000)
    return () => clearInterval(id)
  }, [])

  // Isolated Demo Mode state (ONLY used when isDemo === true)
  const [demoState, setDemoState] = useState(() => (isDemo ? loadDemoState() : buildEmptyDemoState()))

  // Real Live Mode state (populated strictly from FastAPI + MongoDB Atlas)
  const [liveMedicines, setLiveMedicines] = useState([])
  const [liveLowStock, setLiveLowStock] = useState([])
  const [liveExpiring, setLiveExpiring] = useState([])
  const [livePrescriptions, setLivePrescriptions] = useState([])
  const [liveReminders, setLiveReminders] = useState([])
  const [liveTodayOccurrences, setLiveTodayOccurrences] = useState([])
  const [liveUpcomingOccurrences, setLiveUpcomingOccurrences] = useState([])
  const [liveLogs, setLiveLogs] = useState([])
  const [liveNotifications, setLiveNotifications] = useState([])
  const [liveUnreadCount, setLiveUnreadCount] = useState(0)
  const [liveAdherenceSummary, setLiveAdherenceSummary] = useState(null)
  const [liveWeeklyAdherence, setLiveWeeklyAdherence] = useState(null)
  const [liveConversations, setLiveConversations] = useState([])

  const [dataLoading, setDataLoading] = useState(false)
  const [apiError, setApiError] = useState('')
  const [backendConnected, setBackendConnected] = useState(false)

  const activeTimezone = profile?.preferredTimezone || preferences?.timezone || 'Asia/Kolkata'

  // Reset/reload cleanly on mode switches
  useEffect(() => {
    if (isDemo) {
      setDemoState(loadDemoState())
      setApiError('')
      setBackendConnected(false)
      return
    }
    if (!isLive || !isAuthenticated) {
      setLiveMedicines([])
      setLiveLowStock([])
      setLiveExpiring([])
      setLivePrescriptions([])
      setLiveReminders([])
      setLiveTodayOccurrences([])
      setLiveUpcomingOccurrences([])
      setLiveLogs([])
      setLiveNotifications([])
      setLiveUnreadCount(0)
      setLiveAdherenceSummary(null)
      setLiveWeeklyAdherence(null)
      setLiveConversations([])
      setApiError('')
      setBackendConnected(false)
    }
  }, [authMode, isDemo, isLive, isAuthenticated])

  useEffect(() => {
    if (isDemo) {
      localStorage.setItem(STORAGE_KEYS.DEMO_STATE, JSON.stringify(demoState))
    }
  }, [demoState, isDemo])

  const refreshLiveData = useCallback(async () => {
    if (!isLive || !isAuthenticated) return
    if (!configStatus.isApiConfigured) {
      setBackendConnected(false)
      setApiError('Service configuration is incomplete. Please contact support.')
      return
    }

    setDataLoading(true)
    setApiError('')
    try {
      // Trigger missed-dose detection (after grace period), due notifications, and profile sync idempotently
      await Promise.allSettled([
        refreshBackendProfile?.(),
        medicationLogService.getMissedDoses({ lookback_days: 7 }),
        notificationService.generateDue(24),
      ])

      const results = await Promise.allSettled([
        medicineService.listMedicines(),
        medicineService.listLowStock(),
        medicineService.listExpiring(30),
        prescriptionService.listPrescriptions(),
        reminderService.listReminders(),
        reminderService.getTodayReminders(activeTimezone),
        reminderService.getUpcomingReminders(7, activeTimezone),
        medicationLogService.listLogs(),
        notificationService.listNotifications(false),
        notificationService.getUnreadCount(),
        reportService.getSummary(),
        reportService.getWeekly(4),
        assistantService.listConversations(),
      ])

      const pick = (res, fallback) => (res.status === 'fulfilled' ? res.value : fallback)
      const [
        medsRes,
        lowStockRes,
        expiringRes,
        prescriptionsRes,
        remindersRes,
        todayOccRes,
        upcomingOccRes,
        logsRes,
        notificationsRes,
        unreadRes,
        summaryRes,
        weeklyRes,
        conversationsRes,
      ] = results

      if (medsRes.status === 'fulfilled') setLiveMedicines(Array.isArray(medsRes.value) ? medsRes.value : [])
      if (lowStockRes.status === 'fulfilled') setLiveLowStock(Array.isArray(lowStockRes.value) ? lowStockRes.value : [])
      if (expiringRes.status === 'fulfilled') setLiveExpiring(Array.isArray(expiringRes.value) ? expiringRes.value : [])
      if (prescriptionsRes.status === 'fulfilled') setLivePrescriptions(Array.isArray(prescriptionsRes.value) ? prescriptionsRes.value : [])
      if (remindersRes.status === 'fulfilled') setLiveReminders(Array.isArray(remindersRes.value) ? remindersRes.value : [])
      if (todayOccRes.status === 'fulfilled') setLiveTodayOccurrences(Array.isArray(todayOccRes.value) ? todayOccRes.value : [])
      if (upcomingOccRes.status === 'fulfilled') setLiveUpcomingOccurrences(Array.isArray(upcomingOccRes.value) ? upcomingOccRes.value : [])
      if (logsRes.status === 'fulfilled') setLiveLogs(Array.isArray(logsRes.value) ? logsRes.value : [])
      if (notificationsRes.status === 'fulfilled') setLiveNotifications(Array.isArray(notificationsRes.value) ? notificationsRes.value : [])
      if (unreadRes.status === 'fulfilled') setLiveUnreadCount(Number(unreadRes.value?.unread_count || 0))
      if (summaryRes.status === 'fulfilled') setLiveAdherenceSummary(summaryRes.value || null)
      if (weeklyRes.status === 'fulfilled') setLiveWeeklyAdherence(weeklyRes.value || null)
      if (conversationsRes.status === 'fulfilled') setLiveConversations(Array.isArray(conversationsRes.value) ? conversationsRes.value : [])

      // Only raise sync alert if core medication/schedule endpoints failed
      const coreFailed = [medsRes, prescriptionsRes, remindersRes, todayOccRes, logsRes].filter(
        r => r.status === 'rejected'
      )
      const succeededCount = results.filter(r => r.status === 'fulfilled').length
      if (coreFailed.length > 0 || succeededCount === 0) {
        const firstErr = coreFailed[0]?.reason || pick(results.find(r => r.status === 'rejected'), null)
        setBackendConnected(succeededCount > 0)
        setApiError(
          firstErr?.message ||
            'Unable to sync your medication records right now. Check your connection and try again.'
        )
      } else {
        setBackendConnected(true)
        setApiError('')
      }
    } catch (err) {
      setBackendConnected(false)
      setApiError(err.message || 'Unable to sync your medication records right now.')
    } finally {
      setDataLoading(false)
    }
  }, [isLive, isAuthenticated, activeTimezone, refreshBackendProfile])

  useEffect(() => {
    if (isLive && isAuthenticated) {
      refreshLiveData()
      const handleOnline = () => refreshLiveData()
      window.addEventListener('online', handleOnline)
      return () => window.removeEventListener('online', handleOnline)
    }
    return undefined
  }, [isLive, isAuthenticated, refreshLiveData])

  const refreshAdherenceAndLogs = useCallback(async () => {
    if (!isLive || !isAuthenticated || !configStatus.isApiConfigured) return
    const [logs, summary, weekly] = await Promise.all([
      medicationLogService.listLogs(),
      reportService.getSummary(),
      reportService.getWeekly(4),
    ])
    setLiveLogs(Array.isArray(logs) ? logs : [])
    setLiveAdherenceSummary(summary || null)
    setLiveWeeklyAdherence(weekly || null)
  }, [isLive, isAuthenticated])

  const refreshNotifications = useCallback(async () => {
    if (!isLive || !isAuthenticated || !configStatus.isApiConfigured) return
    const [list, unread] = await Promise.all([
      notificationService.listNotifications(false),
      notificationService.getUnreadCount(),
    ])
    setLiveNotifications(Array.isArray(list) ? list : [])
    setLiveUnreadCount(Number(unread?.unread_count || 0))
  }, [isLive, isAuthenticated])

  const generateDueNotifications = useCallback(async () => {
    if (!isLive) return null
    const res = await notificationService.generateDue(24)
    await refreshNotifications()
    return res
  }, [isLive, refreshNotifications])

  const markNotificationRead = useCallback(async notificationId => {
    if (!isLive) return
    await notificationService.markAsRead(notificationId)
    setLiveNotifications(prev =>
      prev.map(n =>
        n.id === notificationId ? { ...n, is_read: true, read_at: new Date().toISOString() } : n
      )
    )
    setLiveUnreadCount(c => Math.max(0, c - 1))
  }, [isLive])

  // ---------------- Demo helpers (never run in Live mode) ----------------
  const logDemoActivity = useCallback((type, text) => {
    setDemoState(prev => ({
      ...prev,
      activity: [
        { id: createId('act'), type, text, timestamp: new Date().toISOString() },
        ...prev.activity.slice(0, 29),
      ],
    }))
  }, [])

  const todayStr = getLocalDateStr()

  // ---------------- Unified normalized views ----------------
  const medById = useMemo(() => {
    const map = new Map()
    const list = isDemo ? demoState.medicines : liveMedicines
    list.forEach(m => map.set(m.id, m))
    return map
  }, [isDemo, demoState.medicines, liveMedicines])

  // Today's live schedule derived from real /reminders/today + /medication-logs
  const liveTodaySchedule = useMemo(() => {
    const nowMs = nowTick
    return liveTodayOccurrences.map(occ => {
      const occMs = new Date(occ.scheduled_at_utc).getTime()
      const med = medById.get(occ.medicine_id)
      // Match log by reminder_id + closest scheduled_at UTC instant (within 60s)
      const matchedLog = liveLogs.find(log => {
        if (log.reminder_id !== occ.reminder_id || !log.scheduled_at) return false
        return Math.abs(new Date(log.scheduled_at).getTime() - occMs) < 60000
      })

      let status
      if (matchedLog) {
        status = matchedLog.status // 'Taken' | 'Skipped' | 'Missed'
      } else if (occMs > nowMs) {
        status = 'Upcoming'
      } else if (nowMs - occMs <= 30 * 60 * 1000) {
        status = 'Due now'
      } else {
        status = 'Scheduled'
      }

      return {
        slotKey: `${occ.reminder_id}__${occ.scheduled_at_utc}`,
        dateStr: todayStr,
        time: occ.reminder_time,
        scheduledAtUtc: occ.scheduled_at_utc,
        scheduledLocal: occ.scheduled_local,
        timezone: occ.timezone,
        reminderId: occ.reminder_id,
        medicineId: occ.medicine_id,
        name: med?.name || occ.title,
        title: occ.title,
        dosage: occ.dosage_strength || med?.dosage_strength || '',
        dosePerAdmin: occ.dose_per_administration || med?.dose_per_administration || '',
        form: med?.medicine_form || med?.stock_unit || 'unit',
        instructions: med?.dosage_instructions || '',
        foodInstructions: occ.food_instructions || med?.food_instructions || '',
        additionalInstructions: occ.additional_instructions || med?.additional_instructions || '',
        slotPeriod: occ.slot_period || null,
        verified: med?.data_source === 'prescription_extracted',
        status,
        logId: matchedLog?.id || null,
        actionAt: matchedLog?.recorded_at || null,
        hasExplicitLog: Boolean(matchedLog),
        autoMarkedMissed: Boolean(matchedLog?.auto_marked_missed),
      }
    })
  }, [liveTodayOccurrences, liveLogs, medById, todayStr, nowTick])

  const getScheduleForDate = useCallback(
    dateStr => {
      if (isLive) {
        if (dateStr === todayStr) return liveTodaySchedule
        // For non-today dates in Live mode, combine upcoming occurrences + real medication logs
        const byKey = new Map()
        liveUpcomingOccurrences.forEach(occ => {
          const dStr = String(occ.scheduled_local || occ.scheduled_at_utc).slice(0, 10)
          if (dStr !== dateStr) return
          const med = medById.get(occ.medicine_id)
          const key = `${occ.reminder_id}__${occ.scheduled_at_utc}`
          byKey.set(key, {
            slotKey: key,
            dateStr,
            time: occ.reminder_time,
            scheduledAtUtc: occ.scheduled_at_utc,
            reminderId: occ.reminder_id,
            medicineId: occ.medicine_id,
            name: med?.name || occ.title,
            title: occ.title,
            dosage: occ.dosage_strength || med?.dosage_strength || '',
            dosePerAdmin: occ.dose_per_administration || med?.dose_per_administration || '',
            form: med?.medicine_form || med?.stock_unit || 'unit',
            instructions: med?.dosage_instructions || '',
            foodInstructions: occ.food_instructions || med?.food_instructions || '',
            additionalInstructions: occ.additional_instructions || med?.additional_instructions || '',
            slotPeriod: occ.slot_period || null,
            verified: med?.data_source === 'prescription_extracted',
            status: 'Upcoming',
            logId: null,
            actionAt: null,
            hasExplicitLog: false,
          })
        })
        liveLogs.forEach(log => {
          const refIso = log.scheduled_at || log.recorded_at
          if (!refIso) return
          const dStr = getLocalDateStr(new Date(refIso))
          if (dStr !== dateStr) return
          const dt = new Date(refIso)
          const time = `${String(dt.getHours()).padStart(2, '0')}:${String(dt.getMinutes()).padStart(2, '0')}`
          const med = medById.get(log.medicine_id)
          const key = log.reminder_id && log.scheduled_at ? `${log.reminder_id}__${log.scheduled_at}` : log.id
          byKey.set(key, {
            slotKey: key,
            dateStr,
            time,
            scheduledAtUtc: log.scheduled_at || log.recorded_at,
            reminderId: log.reminder_id,
            medicineId: log.medicine_id,
            name: med?.name || 'Medicine',
            dosage: med?.dosage_strength || '',
            dosePerAdmin: med?.dose_per_administration || '',
            form: med?.medicine_form || med?.stock_unit || 'unit',
            instructions: med?.dosage_instructions || '',
            foodInstructions: med?.food_instructions || '',
            additionalInstructions: med?.additional_instructions || '',
            slotPeriod: null,
            verified: med?.data_source === 'prescription_extracted',
            status: log.status,
            logId: log.id,
            actionAt: log.recorded_at,
            hasExplicitLog: true,
            autoMarkedMissed: Boolean(log.auto_marked_missed),
          })
        })
        return [...byKey.values()].sort((a, b) => a.time.localeCompare(b.time))
      }

      // Demo Mode schedule derived from demo medicines & doseLogs
      const nowHHMM = getCurrentHHMM()
      const dueWindowStart = subtractMinutesHHMM(nowHHMM, 30)
      const items = []
      demoState.medicines.forEach(med => {
        if (med.status === 'Archived' || med.status === 'Discontinued' || med.status === 'Completed') return
        if (med.start && dateStr < med.start) return
        if (med.end && dateStr > med.end) return
        ;(med.times || []).forEach(time => {
          const slotKey = makeDoseSlotKey(dateStr, med.id, time)
          const log = demoState.doseLogs[slotKey]
          let status
          if (log?.status === 'Taken' || log?.status === 'Skipped') status = log.status
          else if (dateStr < todayStr) status = 'Missed'
          else if (dateStr === todayStr) {
            if (time < dueWindowStart) status = 'Missed'
            else if (time <= nowHHMM) status = 'Due now'
            else status = 'Upcoming'
          } else status = 'Upcoming'

          items.push({
            slotKey,
            dateStr,
            time,
            medicineId: med.id,
            name: med.name,
            dosage: med.dosage,
            dosePerAdmin: med.dosePerAdmin || '',
            form: med.form || 'Tablet',
            instructions: med.instructions || '',
            foodInstructions: med.foodInstructions || '',
            additionalInstructions: med.additionalInstructions || '',
            slotPeriod: null,
            verified: Boolean(med.verified),
            status,
            actionAt: log?.actionAt || null,
            hasExplicitLog: Boolean(log),
          })
        })
      })
      return items.sort((a, b) => a.time.localeCompare(b.time) || a.name.localeCompare(b.name))
    },
    [isLive, todayStr, liveTodaySchedule, liveUpcomingOccurrences, liveLogs, medById, demoState]
  )

  const getCompletedTreatmentsForDate = useCallback(
    dateStr => {
      const list = isDemo ? demoState.medicines : liveMedicines
      return list
        .filter(med => {
          const st = med.status || 'Active'
          if (st === 'Discontinued' || st === 'Archived') return false
          const endStr = isLive ? med.end_date : med.end
          if (st === 'Completed') return true
          return Boolean(endStr && endStr < dateStr)
        })
        .map(med => ({
          id: med.id,
          name: med.name,
          dosage: isLive ? med.dosage_strength || '' : med.dosage || '',
          dosePerAdmin: isLive ? med.dose_per_administration || '' : med.dosePerAdmin || '',
          duration: med.duration || '',
          endDate: isLive ? med.end_date || '' : med.end || '',
          verified: isLive ? med.data_source === 'prescription_extracted' : Boolean(med.verified),
        }))
    },
    [isDemo, isLive, demoState.medicines, liveMedicines]
  )

  const todaySchedule = useMemo(() => getScheduleForDate(todayStr), [getScheduleForDate, todayStr])

  const getDailySeries = useCallback(
    (rangeDays = 7) => {
      const days = []
      for (let i = rangeDays - 1; i >= 0; i -= 1) {
        const dStr = addDays(todayStr, -i)
        const list = getScheduleForDate(dStr)
        days.push({
          dateStr: dStr,
          day: i === 0 ? 'Today' : formatShortWeekday(dStr),
          Taken: list.filter(d => d.status === 'Taken').length,
          Missed: list.filter(d => d.status === 'Missed').length,
          Skipped: list.filter(d => d.status === 'Skipped').length,
        })
      }
      return days
    },
    [getScheduleForDate, todayStr]
  )

  // ---------------- Dose logging (explicit user action only!) ----------------
  const setDoseStatus = useCallback(
    async (slotKey, status, meta = {}) => {
      if (isLive) {
        try {
          if (meta.logId) {
            // Existing log (e.g. Missed/Taken/Skipped) -> explicit correction via PUT /medication-logs/{id}
            await medicationLogService.updateLog(meta.logId, {
              status,
              recorded_at: new Date().toISOString(),
            })
          } else {
            await medicationLogService.createLog({
              medicine_id: meta.medicineId,
              reminder_id: meta.reminderId || null,
              scheduled_at: meta.scheduledAtUtc || new Date().toISOString(),
              recorded_at: new Date().toISOString(),
              status,
            })
          }
          await refreshAdherenceAndLogs()
          notify({
            title: `Recorded as ${status}`,
            message: `${meta.name || 'Dose'} updated.`,
            type: status === 'Taken' ? 'success' : 'warning',
          })
        } catch (err) {
          notify({ title: 'Could not log dose', message: err.message, type: 'error' })
        }
        return
      }

      // Demo Mode (includes Undo support)
      const previousLog = demoState.doseLogs[slotKey]
      const applyLocal = nextLog => {
        setDemoState(prev => {
          const nextLogs = { ...prev.doseLogs }
          if (!nextLog) delete nextLogs[slotKey]
          else nextLogs[slotKey] = nextLog
          return { ...prev, doseLogs: nextLogs }
        })
      }

      if (status === 'Undo') {
        applyLocal(previousLog?.previous || null)
        notify({ title: 'Action undone', message: `${meta.name || 'Dose'} restored.`, type: 'info' })
        return
      }

      applyLocal({ status, actionAt: new Date().toISOString(), previous: previousLog || null })
      if (meta.name) logDemoActivity('dose', `${meta.name} ${meta.dosage || ''} (${meta.time || ''}) marked as ${status}`)
      notify({
        title: `Marked as ${status}`,
        message: meta.name ? `${meta.name} ${meta.dosage || ''} at ${meta.time || ''}` : 'Dose updated.',
        type: status === 'Taken' ? 'success' : 'warning',
        action: {
          label: 'Undo',
          onClick: () => applyLocal(previousLog || null),
        },
      })
    },
    [isLive, refreshAdherenceAndLogs, demoState.doseLogs, logDemoActivity, notify]
  )

  // ---------------- Medicines CRUD ----------------
  const addMedicine = useCallback(
    async input => {
      if (isLive) {
        const created = await medicineService.createMedicine({
          name: input.name.trim(),
          generic_name: input.genericName?.trim() || null,
          category: input.category?.trim() || null,
          medicine_form: input.form?.trim() || null,
          dosage_strength: input.dosage?.trim() || null,
          dose_per_administration: input.dosePerAdmin?.trim() || null,
          dosage_instructions: input.instructions?.trim() || null,
          food_instructions: input.foodInstructions?.trim() || null,
          additional_instructions: input.additionalInstructions?.trim() || null,
          frequency_pattern: input.frequencyPattern?.trim() || null,
          frequency: input.frequency?.trim() || null,
          duration: input.duration?.trim() || null,
          start_date: input.start || null,
          end_date: input.end || null,
          stock_quantity: Number(input.stockQuantity ?? 0),
          stock_unit: input.stockUnit?.trim() || 'tablets',
          low_stock_threshold: Number(input.lowStockThreshold ?? 5),
          expiry_date: input.expiryDate || null,
          notes: input.notes?.trim() || null,
          status: input.status || 'Active',
          data_source: 'user_entered',
        })
        await refreshLiveData()
        notify({ title: 'Medicine saved', message: `${created.name} added to your medicines.`, type: 'success' })
        return created
      }

      const newMed = {
        id: createId('med'),
        name: input.name.trim(),
        genericName: input.genericName?.trim() || '',
        dosage: input.dosage.trim(),
        form: input.form || 'Tablet',
        frequency: input.frequency || 'Once daily',
        times: [...new Set((input.times || ['09:00']).filter(Boolean))].sort(),
        start: input.start || todayStr,
        end: input.end || addDays(todayStr, 30),
        instructions: input.instructions?.trim() || '',
        notes: input.notes?.trim() || '',
        stockQuantity: Number(input.stockQuantity ?? 0),
        stockUnit: input.stockUnit || 'tablets',
        lowStockThreshold: Number(input.lowStockThreshold ?? 5),
        expiryDate: input.expiryDate || '',
        status: 'Active',
        verified: false,
        source: 'manual',
        prescriptionId: null,
        doctorName: input.doctorName?.trim() || '',
      }
      setDemoState(prev => ({ ...prev, medicines: [newMed, ...prev.medicines] }))
      logDemoActivity('medicine', `Added ${newMed.name} ${newMed.dosage}`)
      notify({ title: 'Medicine added', message: `${newMed.name} added to Demo Mode schedule.`, type: 'success' })
      return newMed
    },
    [isLive, refreshLiveData, todayStr, logDemoActivity, notify]
  )

  const updateMedicine = useCallback(
    async (id, input) => {
      if (isLive) {
        const updated = await medicineService.updateMedicine(id, {
          name: input.name?.trim(),
          generic_name: input.genericName?.trim() || null,
          category: input.category?.trim() || null,
          medicine_form: input.form?.trim() || null,
          dosage_strength: input.dosage?.trim() || null,
          dose_per_administration: input.dosePerAdmin?.trim() || null,
          dosage_instructions: input.instructions?.trim() || null,
          food_instructions: input.foodInstructions?.trim() || null,
          additional_instructions: input.additionalInstructions?.trim() || null,
          frequency_pattern: input.frequencyPattern?.trim() || null,
          frequency: input.frequency?.trim() || null,
          duration: input.duration?.trim() || null,
          start_date: input.start || null,
          end_date: input.end || null,
          stock_quantity: input.stockQuantity !== undefined ? Number(input.stockQuantity) : undefined,
          stock_unit: input.stockUnit?.trim() || undefined,
          low_stock_threshold: input.lowStockThreshold !== undefined ? Number(input.lowStockThreshold) : undefined,
          expiry_date: input.expiryDate || null,
          notes: input.notes?.trim() || null,
          status: input.status || undefined,
        })
        await refreshLiveData()
        notify({ title: 'Medicine updated', message: `${updated.name} saved.`, type: 'success' })
        return updated
      }

      setDemoState(prev => ({
        ...prev,
        medicines: prev.medicines.map(med =>
          med.id === id
            ? {
                ...med,
                ...input,
                times: input.times ? [...new Set(input.times.filter(Boolean))].sort() : med.times,
              }
            : med
        ),
      }))
      logDemoActivity('medicine', `Updated ${input.name || 'medicine'}`)
      notify({ title: 'Medicine updated', type: 'success' })
      return null
    },
    [isLive, refreshLiveData, logDemoActivity, notify]
  )

  const updateMedicineStatus = useCallback(
    async (id, nextStatus) => {
      if (isLive) {
        const updated = await medicineService.updateStatus(id, nextStatus)
        await refreshLiveData()
        notify({ title: 'Status updated', message: `${updated.name} is now ${nextStatus}.`, type: 'success' })
        return updated
      }
      setDemoState(prev => ({
        ...prev,
        medicines: prev.medicines.map(m => (m.id === id ? { ...m, status: nextStatus } : m)),
      }))
      notify({ title: 'Status updated', message: `Marked as ${nextStatus}.`, type: 'info' })
      return null
    },
    [isLive, refreshLiveData, notify]
  )

  const deleteMedicine = useCallback(
    async id => {
      if (isLive) {
        await medicineService.deleteMedicine(id)
        await refreshLiveData()
        notify({ title: 'Medicine deleted', type: 'info' })
        return
      }
      setDemoState(prev => ({ ...prev, medicines: prev.medicines.filter(m => m.id !== id) }))
      notify({ title: 'Medicine removed (Demo)', type: 'info' })
    },
    [isLive, refreshLiveData, notify]
  )

  const updateMedicineStock = useCallback(
    async (id, stockPayload) => {
      if (isLive) {
        const updated = await medicineService.updateStock(id, stockPayload)
        await refreshLiveData()
        notify({ title: 'Stock updated', message: `${updated.name}: ${updated.stock_quantity} ${updated.stock_unit}`, type: 'success' })
        return updated
      }
      return null
    },
    [isLive, refreshLiveData, notify]
  )

  // ---------------- Reminders CRUD (Live FastAPI + MongoDB) ----------------
  const createReminder = useCallback(async payload => {
    const created = await reminderService.createReminder(payload)
    await refreshLiveData()
    notify({ title: 'Reminder created', message: `${created.title} at ${created.reminder_time}`, type: 'success' })
    return created
  }, [refreshLiveData, notify])

  const updateReminder = useCallback(async (id, payload) => {
    const updated = await reminderService.updateReminder(id, payload)
    await refreshLiveData()
    notify({ title: 'Reminder updated', type: 'success' })
    return updated
  }, [refreshLiveData, notify])

  const toggleReminderStatus = useCallback(async (id, isActive) => {
    const updated = await reminderService.updateStatus(id, isActive)
    await refreshLiveData()
    notify({ title: isActive ? 'Reminder resumed' : 'Reminder paused', type: 'info' })
    return updated
  }, [refreshLiveData, notify])

  const deleteReminder = useCallback(async id => {
    await reminderService.deleteReminder(id)
    await refreshLiveData()
    notify({ title: 'Reminder deleted', type: 'info' })
  }, [refreshLiveData, notify])

  const createRemindersFromPrescription = useCallback(async (prescriptionId, payload) => {
    const res = await prescriptionService.createRemindersFromPrescription(prescriptionId, payload)
    await refreshLiveData()
    const createdCount = res.created_reminders?.length || 0
    notify({
      title: createdCount > 0 ? 'Reminders scheduled' : 'Schedule already up to date',
      message:
        createdCount > 0
          ? `${createdCount} reminder${createdCount === 1 ? '' : 's'} created for your confirmed prescription.`
          : 'Existing reminder schedule preserved without duplicates.',
      type: createdCount > 0 ? 'success' : 'info',
    })
    return res
  }, [refreshLiveData, notify])

  // ---------------- Demo prescription save & chat helpers ----------------
  const saveDemoPrescription = useCallback(
    ({ fileMeta, clinicName, doctorName, prescriptionDate, notes, medicinesList }) => {
      const rxId = createId('rx')
      const createdMeds = medicinesList.map(m => ({
        id: createId('med'),
        name: m.name.trim(),
        genericName: m.genericName?.trim() || '',
        dosage: m.dosage.trim(),
        form: m.form || 'Tablet',
        frequency: m.frequency || 'Once daily',
        times: [...new Set((m.times || ['09:00']).filter(Boolean))].sort(),
        start: m.start || todayStr,
        end: m.end || addDays(todayStr, 7),
        instructions: m.instructions?.trim() || '',
        notes: m.notes?.trim() || '',
        status: 'Active',
        verified: true,
        source: 'prescription',
        prescriptionId: rxId,
        doctorName: doctorName?.trim() || '',
      }))
      const newRx = {
        id: rxId,
        fileName: fileMeta.name,
        fileType: fileMeta.type,
        fileSize: fileMeta.size,
        uploadedAt: new Date().toISOString(),
        prescriptionDate: prescriptionDate || todayStr,
        clinicName: clinicName?.trim() || 'Clinic not specified',
        doctorName: doctorName?.trim() || 'Doctor not specified',
        notes: notes?.trim() || '',
        status: 'Verified',
        isDemoSample: true,
        medicineIds: createdMeds.map(m => m.id),
      }
      setDemoState(prev => ({
        ...prev,
        prescriptions: [newRx, ...prev.prescriptions],
        medicines: [...createdMeds, ...prev.medicines],
      }))
      logDemoActivity('prescription', `Verified ${newRx.fileName} — ${createdMeds.length} medicines saved`)
      notify({
        title: 'Demo prescription verified',
        message: `${createdMeds.length} medicine(s) saved to Demo state.`,
        type: 'success',
      })
      return { prescription: newRx, medicines: createdMeds }
    },
    [todayStr, logDemoActivity, notify]
  )

  const appendDemoChatMessage = useCallback(message => {
    setDemoState(prev => ({
      ...prev,
      chatMessages: [...prev.chatMessages, { id: createId('msg'), timestamp: new Date().toISOString(), ...message }],
    }))
  }, [])

  const clearDemoChatMessages = useCallback(() => {
    setDemoState(prev => ({
      ...prev,
      chatMessages: [
        {
          id: createId('msg'),
          role: 'assistant',
          text: 'Chat cleared. Ask anything about your sample saved medicines, schedule, or prescription instructions.',
          timestamp: new Date().toISOString(),
          sources: [],
        },
      ],
    }))
    notify({ title: 'Conversation cleared', type: 'info' })
  }, [notify])

  const resetDemoData = useCallback(() => {
    if (!isDemo) return
    const fresh = buildInitialDemoState()
    setDemoState(fresh)
    localStorage.setItem(STORAGE_KEYS.DEMO_STATE, JSON.stringify(fresh))
    notify({ title: 'Demo data reset', type: 'info' })
  }, [isDemo, notify])

  // ---------------- Normalized exposed values ----------------
  const medicines = isDemo ? demoState.medicines : liveMedicines
  const prescriptions = isDemo ? demoState.prescriptions : livePrescriptions
  const activeMedicines = useMemo(
    () => medicines.filter(m => m.status === 'Active'),
    [medicines]
  )

  const weeklySeries = useMemo(() => getDailySeries(7), [getDailySeries])

  const weeklyTotals = useMemo(() => {
    if (isLive && liveAdherenceSummary) {
      return {
        taken: liveAdherenceSummary.taken_count ?? 0,
        missed: liveAdherenceSummary.missed_count ?? 0,
        skipped: liveAdherenceSummary.skipped_count ?? 0,
        adherence:
          liveAdherenceSummary.adherence_percentage === null ||
          liveAdherenceSummary.adherence_percentage === undefined
            ? null
            : Math.round(liveAdherenceSummary.adherence_percentage),
      }
    }
    const taken = weeklySeries.reduce((sum, d) => sum + d.Taken, 0)
    const missed = weeklySeries.reduce((sum, d) => sum + d.Missed, 0)
    const skipped = weeklySeries.reduce((sum, d) => sum + d.Skipped, 0)
    return { taken, missed, skipped, adherence: computeAdherence(taken, missed, skipped) }
  }, [isLive, liveAdherenceSummary, weeklySeries])

  // Live activity derived from real medication logs & prescriptions
  const activity = useMemo(() => {
    if (isDemo) return demoState.activity
    const items = []
    liveLogs.slice(0, 6).forEach(log => {
      const med = medById.get(log.medicine_id)
      items.push({
        id: `log_${log.id}`,
        type: 'dose',
        text: `${med?.name || 'Medicine'} marked as ${log.status}${log.auto_marked_missed ? ' (after grace period)' : ''}`,
        timestamp: log.recorded_at || log.created_at,
      })
    })
    livePrescriptions.slice(0, 3).forEach(rx => {
      items.push({
        id: `rx_${rx.id}`,
        type: 'prescription',
        text: `${rx.original_filename} (${rx.verification_status})`,
        timestamp: rx.uploaded_at || rx.created_at,
      })
    })
    return items.sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp)).slice(0, 8)
  }, [isDemo, demoState.activity, liveLogs, livePrescriptions, medById])

  const value = useMemo(
    () => ({
      prescriptions,
      medicines,
      activeMedicines,
      lowStockMedicines: liveLowStock,
      expiringMedicines: liveExpiring,
      reminders: liveReminders,
      upcomingOccurrences: liveUpcomingOccurrences,
      medicationLogs: liveLogs,
      notifications: liveNotifications,
      unreadCount: liveUnreadCount,
      adherenceSummary: liveAdherenceSummary,
      weeklyAdherence: liveWeeklyAdherence,
      conversations: liveConversations,
      activity,
      chatMessages: demoState.chatMessages,
      todayStr,
      todaySchedule,
      weeklySeries,
      weeklyTotals,
      dataLoading,
      apiError,
      backendConnected,
      activeTimezone,
      refreshLiveData,
      refreshAdherenceAndLogs,
      refreshNotifications,
      generateDueNotifications,
      markNotificationRead,
      getScheduleForDate,
      getCompletedTreatmentsForDate,
      getDailySeries,
      setDoseStatus,
      addMedicine,
      updateMedicine,
      updateMedicineStatus,
      deleteMedicine,
      updateMedicineStock,
      createReminder,
      updateReminder,
      toggleReminderStatus,
      deleteReminder,
      createRemindersFromPrescription,
      saveDemoPrescription,
      appendDemoChatMessage,
      clearDemoChatMessages,
      resetDemoData,
      setLiveConversations,
    }),
    [
      prescriptions,
      medicines,
      activeMedicines,
      liveLowStock,
      liveExpiring,
      liveReminders,
      liveUpcomingOccurrences,
      liveLogs,
      liveNotifications,
      liveUnreadCount,
      liveAdherenceSummary,
      liveWeeklyAdherence,
      liveConversations,
      activity,
      demoState.chatMessages,
      todayStr,
      todaySchedule,
      weeklySeries,
      weeklyTotals,
      dataLoading,
      apiError,
      backendConnected,
      activeTimezone,
      refreshLiveData,
      refreshAdherenceAndLogs,
      refreshNotifications,
      generateDueNotifications,
      markNotificationRead,
      getScheduleForDate,
      getCompletedTreatmentsForDate,
      getDailySeries,
      setDoseStatus,
      addMedicine,
      updateMedicine,
      updateMedicineStatus,
      deleteMedicine,
      updateMedicineStock,
      createReminder,
      updateReminder,
      toggleReminderStatus,
      deleteReminder,
      createRemindersFromPrescription,
      saveDemoPrescription,
      appendDemoChatMessage,
      clearDemoChatMessages,
      resetDemoData,
    ]
  )

  return <AppDataContext.Provider value={value}>{children}</AppDataContext.Provider>
}

export function useAppData() {
  const ctx = useContext(AppDataContext)
  if (!ctx) throw new Error('useAppData must be used within AppDataProvider')
  return ctx
}
