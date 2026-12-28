import { useEffect, useMemo, useState } from 'react'
import { Download, Printer, CheckCircle2, SkipForward, AlertCircle, TrendingUp } from 'lucide-react'
import { Badge, Button, Card, EmptyState, PageHeader, StatCard } from '../components/ui'
import { AdherenceBarChart, StatusDonutChart } from '../components/medication/AdherenceChart'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { reportService } from '../services/api'
import { accountService } from '../services/platformService'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { addDays, computeAdherence, exportToCsv, formatDate } from '../lib/utils'

const DEMO_RANGES = [
  { label: '7 Days', value: 7 },
  { label: '14 Days', value: 14 },
]

export default function Reports() {
  const { isDemo, isLive } = useAuth()
  const { notify } = useToast()
  const { t, lang, formatNumberLocale } = useTranslation()
  const [downloadingPdf, setDownloadingPdf] = useState(false)
  const {
    medicines,
    todayStr,
    adherenceSummary,
    weeklyAdherence,
    backendConnected,
    getDailySeries,
    getScheduleForDate,
  } = useAppData()

  const [rangeDays, setRangeDays] = useState(7)
  const [liveMedRows, setLiveMedRows] = useState([])
  const [loadingMeds, setLoadingMeds] = useState(false)

  // Fetch per-medicine adherence from FastAPI /adherence/medicine/{id} in Live mode
  useEffect(() => {
    if (!isLive || !backendConnected || medicines.length === 0) {
      setLiveMedRows([])
      return undefined
    }
    let cancelled = false
    setLoadingMeds(true)
    Promise.allSettled(
      medicines
        .filter(m => m.status !== 'Discontinued')
        .map(m => reportService.getMedicineAdherence(m.id))
    )
      .then(results => {
        if (cancelled) return
        const rows = results
          .filter(r => r.status === 'fulfilled' && r.value)
          .map(r => r.value)
        setLiveMedRows(rows)
      })
      .finally(() => {
        if (!cancelled) setLoadingMeds(false)
      })
    const handleDownloadPdf = async () => {
    if (!isLive) return
    setDownloadingPdf(true)
    try {
      const { blob } = await accountService.downloadPdfReport()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `meditrack-adherence-${todayStr}.pdf`
      a.click()
      URL.revokeObjectURL(url)
      notify({ title: 'PDF report downloaded', type: 'success' })
    } catch (err) {
      notify({ title: 'PDF export failed', message: err.message, type: 'error' })
    } finally {
      setDownloadingPdf(false)
    }
  }

  return () => {
      cancelled = true
    }
  }, [isLive, backendConnected, medicines])

  const demoSeries = useMemo(() => getDailySeries(rangeDays), [getDailySeries, rangeDays])

  const chartSeries = useMemo(() => {
    if (isLive && weeklyAdherence?.data) {
      return weeklyAdherence.data.map(pt => ({
        day: `${formatDate(pt.week_start, { day: 'numeric', month: 'short' })}`,
        Taken: pt.taken_count,
        Skipped: pt.skipped_count,
        Missed: pt.missed_count,
      }))
    }
    return demoSeries
  }, [isLive, weeklyAdherence, demoSeries])

  const totals = useMemo(() => {
    if (isLive) {
      return {
        taken: adherenceSummary?.taken_count ?? 0,
        skipped: adherenceSummary?.skipped_count ?? 0,
        missed: adherenceSummary?.missed_count ?? 0,
        adherence:
          adherenceSummary?.adherence_percentage === null ||
          adherenceSummary?.adherence_percentage === undefined
            ? null
            : Math.round(adherenceSummary.adherence_percentage),
      }
    }
    const taken = demoSeries.reduce((sum, d) => sum + d.Taken, 0)
    const skipped = demoSeries.reduce((sum, d) => sum + d.Skipped, 0)
    const missed = demoSeries.reduce((sum, d) => sum + d.Missed, 0)
    return { taken, skipped, missed, adherence: computeAdherence(taken, missed, skipped) }
  }, [isLive, adherenceSummary, demoSeries])

  const perMedicineRows = useMemo(() => {
    if (isLive) {
      return liveMedRows.map(row => ({
        id: row.medicine_id,
        name: row.medicine_name,
        dosage: '',
        taken: row.taken_count,
        skipped: row.skipped_count,
        missed: row.missed_count,
        adherence:
          row.adherence_percentage === null || row.adherence_percentage === undefined
            ? null
            : Math.round(row.adherence_percentage),
      }))
    }
    const stats = new Map()
    for (let i = 0; i < rangeDays; i += 1) {
      const dateStr = addDays(todayStr, -i)
      getScheduleForDate(dateStr).forEach(item => {
        if (item.status === 'Upcoming' || item.status === 'Due now') return
        if (!stats.has(item.medicineId)) {
          stats.set(item.medicineId, {
            id: item.medicineId,
            name: item.name,
            dosage: item.dosage,
            taken: 0,
            skipped: 0,
            missed: 0,
          })
        }
        const entry = stats.get(item.medicineId)
        if (item.status === 'Taken') entry.taken += 1
        if (item.status === 'Skipped') entry.skipped += 1
        if (item.status === 'Missed') entry.missed += 1
      })
    }
    return [...stats.values()].map(item => ({
      ...item,
      adherence: computeAdherence(item.taken, item.missed, item.skipped),
    }))
  }, [isLive, liveMedRows, rangeDays, todayStr, getScheduleForDate])

  const handleExportCsv = () => {
    if (isLive) {
      exportToCsv(
        `meditrack-adherence-${todayStr}.csv`,
        [t('reports.colMedicine'), t('reports.colTaken'), t('reports.colSkipped'), t('reports.colMissed'), t('reports.colAdherence')],
        perMedicineRows.map(r => [r.name, r.taken, r.skipped, r.missed, r.adherence ?? 'N/A'])
      )
      return
    }
    const rows = []
    for (let i = 0; i < rangeDays; i += 1) {
      const dateStr = addDays(todayStr, -i)
      getScheduleForDate(dateStr).forEach(item => {
        rows.push([dateStr, item.time, item.name, item.dosage, item.status])
      })
    }
    exportToCsv(`meditrack-demo-${rangeDays}d-${todayStr}.csv`, ['Date', 'Time', 'Medicine', 'Dosage', 'Status'], rows)
  }

  const handleDownloadPdf = async () => {
    if (!isLive) return
    setDownloadingPdf(true)
    try {
      const { blob } = await accountService.downloadPdfReport()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `meditrack-adherence-${todayStr}.pdf`
      a.click()
      URL.revokeObjectURL(url)
      notify({ title: 'PDF report downloaded', type: 'success' })
    } catch (err) {
      notify({ title: 'PDF export failed', message: err.message, type: 'error' })
    } finally {
      setDownloadingPdf(false)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('reports.title')}
        subtitle={t('reports.subtitle')}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
        actions={
          <div className="no-print flex flex-wrap items-center gap-2">
            {isDemo && (
              <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 dark:border-slate-700 dark:bg-slate-900">
                {DEMO_RANGES.map(r => (
                  <button
                    key={r.value}
                    type="button"
                    onClick={() => setRangeDays(r.value)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                      rangeDays === r.value ? 'bg-teal-700 text-white' : 'text-slate-600 dark:text-slate-300'
                    }`}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
            )}
            <Button variant="secondary" size="sm" onClick={handleExportCsv}>
              <Download size={14} /> {t('reports.exportCsv')}
            </Button>
            {isLive && (
              <Button variant="secondary" size="sm" loading={downloadingPdf} onClick={handleDownloadPdf}>
                <Download size={14} /> {t('reports.exportPdf')}
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={() => window.print()}>
              <Printer size={14} /> {t('reports.print')}
            </Button>
          </div>
        }
      />

      {lang !== 'en' && (
        <div className="no-print rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-2.5 text-xs text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
          {t('reports.pdfNotice')}
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard
          label={t('reports.overallAdherence')}
          value={totals.adherence === null ? '—' : `${totals.adherence}%`}
          sublabel={
            isLive && adherenceSummary
              ? `${formatDate(adherenceSummary.start_date)} – ${formatDate(adherenceSummary.end_date)}`
              : `${rangeDays}d`
          }
          icon={TrendingUp}
          tone="teal"
          progress={totals.adherence ?? 0}
        />
        <StatCard label={t('reports.dosesTaken')} value={formatNumberLocale(totals.taken)} icon={CheckCircle2} tone="emerald" />
        <StatCard label={t('reports.dosesSkipped')} value={formatNumberLocale(totals.skipped)} icon={SkipForward} tone="amber" />
        <StatCard label={t('reports.dosesMissed')} value={formatNumberLocale(totals.missed)} icon={AlertCircle} tone={totals.missed > 0 ? 'rose' : 'slate'} />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.5fr_1fr]">
        <Card className="space-y-3">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">
              {isLive ? t('reports.weeklyTrend') : t('reports.dailyBreakdown')}
            </h2>
            <p className="text-xs text-slate-500">
              {t('reports.subtitle')}
            </p>
          </div>
          <AdherenceBarChart data={chartSeries} height={280} />
        </Card>

        <Card className="space-y-3">
          <div>
            <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">{t('reports.statusDist')}</h2>
            <p className="text-xs text-slate-500">{t('reports.subtitle')}</p>
          </div>
          <StatusDonutChart taken={totals.taken} skipped={totals.skipped} missed={totals.missed} height={230} />
          <div className="grid grid-cols-3 gap-2 border-t border-slate-100 pt-3 text-center text-xs dark:border-slate-800">
            <div><p className="font-bold tabular-nums text-teal-700 dark:text-teal-400">{formatNumberLocale(totals.taken)}</p><p className="text-slate-500">{t('status.Taken')}</p></div>
            <div><p className="font-bold tabular-nums text-amber-600 dark:text-amber-400">{formatNumberLocale(totals.skipped)}</p><p className="text-slate-500">{t('status.Skipped')}</p></div>
            <div><p className="font-bold tabular-nums text-rose-600 dark:text-rose-400">{formatNumberLocale(totals.missed)}</p><p className="text-slate-500">{t('status.Missed')}</p></div>
          </div>
        </Card>
      </div>

      <Card className="overflow-hidden p-0">
        <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <h2 className="font-display text-base font-bold text-slate-900 dark:text-white">{t('reports.perMedicineTitle')}</h2>
        </div>
        {loadingMeds ? (
          <p className="p-6 text-center text-sm text-slate-500">{t('common.loading')}</p>
        ) : perMedicineRows.length === 0 ? (
          <div className="p-6">
            <EmptyState
              icon={TrendingUp}
              title={t('reports.emptyTitle')}
              description={t('reports.emptyDesc')}
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:border-slate-800 dark:bg-slate-900/70">
                <tr>
                  <th className="px-5 py-3">{t('reports.colMedicine')}</th>
                  <th className="px-5 py-3">{t('reports.colTaken')}</th>
                  <th className="px-5 py-3">{t('reports.colSkipped')}</th>
                  <th className="px-5 py-3">{t('reports.colMissed')}</th>
                  <th className="px-5 py-3">{t('reports.colAdherence')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {perMedicineRows.map(row => (
                  <tr key={row.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-900/40">
                    <td className="px-5 py-3.5">
                      <p className="font-semibold text-slate-900 dark:text-white">{row.name}</p>
                      {row.dosage && <p className="text-xs text-slate-500">{row.dosage}</p>}
                    </td>
                    <td className="px-5 py-3.5 font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">{row.taken}</td>
                    <td className="px-5 py-3.5 font-semibold tabular-nums text-amber-600 dark:text-amber-400">{row.skipped}</td>
                    <td className="px-5 py-3.5 font-semibold tabular-nums text-rose-600 dark:text-rose-400">{row.missed}</td>
                    <td className="px-5 py-3.5">
                      <div className="flex items-center gap-3">
                        <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                          <div className="h-full rounded-full bg-teal-600" style={{ width: `${row.adherence ?? 0}%` }} />
                        </div>
                        <span className="font-display text-xs font-bold tabular-nums">
                          {row.adherence === null ? '—' : `${row.adherence}%`}
                        </span>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
