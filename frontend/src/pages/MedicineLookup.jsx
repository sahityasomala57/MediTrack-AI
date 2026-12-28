import { useEffect, useState } from 'react'
import {
  Search,
  ShieldAlert,
  ExternalLink,
  ScanLine,
  Upload as UploadIcon,
  Trash2,
  AlertTriangle,
  BookOpen,
  Plus,
  X,
} from 'lucide-react'
import { AlertBanner, Badge, Button, Card, EmptyState, PageHeader } from '../components/ui'
import { MedicineModal } from '../components/medication/MedicineModal'
import { VoiceMicButton } from '../components/ui/VoiceMicButton'
import { useAppData } from '../context/AppDataContext'
import { useAuth } from '../context/AuthContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { labelService, medicineInfoService } from '../services/platformService'

const TABS = [
  { id: 'search', labelKey: 'lookup.tabInfo', icon: Search },
  { id: 'interactions', labelKey: 'lookup.tabInteractions', icon: ShieldAlert },
  { id: 'labels', labelKey: 'lookup.tabLabels', icon: ScanLine },
]

export default function MedicineLookup() {
  const { isLive } = useAuth()
  const { medicines, addMedicine } = useAppData()
  const { notify } = useToast()
  const { t } = useTranslation()

  const [tab, setTab] = useState('search')

  // Tab 1: Authoritative openFDA / DailyMed search
  const [query, setQuery] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchResult, setSearchResult] = useState(null)
  const [searchError, setSearchError] = useState('')

  // Tab 2: Drug interaction check
  const [medInput, setMedInput] = useState('')
  const [selectedMeds, setSelectedMeds] = useState([])
  const [checkingInter, setCheckingInter] = useState(false)
  const [interResult, setInterResult] = useState(null)
  const [interError, setInterError] = useState('')

  // Tab 3: Medicine packaging / label recognition
  const [labelFile, setLabelFile] = useState(null)
  const [labelPreviewUrl, setLabelPreviewUrl] = useState('')
  const [scanning, setScanning] = useState(false)
  const [labelScans, setLabelScans] = useState([])
  const [latestScan, setLatestScan] = useState(null)
  const [labelError, setLabelError] = useState('')
  const [addModalMed, setAddModalMed] = useState(null)

  useEffect(() => {
    if (!labelFile) {
      setLabelPreviewUrl('')
      return undefined
    }
    const url = URL.createObjectURL(labelFile)
    setLabelPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [labelFile])

  useEffect(() => {
    if (tab === 'labels' && isLive) {
      labelService.list().then(setLabelScans).catch(() => {})
    }
  }, [tab, isLive])

  const handleSearch = async (overrideQuery) => {
    const q = (overrideQuery ?? query).trim()
    if (q.length < 2) {
      setSearchError('Enter at least 2 characters (brand or generic name).')
      return
    }
    if (!isLive) {
      setSearchError('Sign in with your account to query live FDA/DailyMed medicine information.')
      return
    }
    setSearchError('')
    setSearching(true)
    try {
      const data = await medicineInfoService.search(q)
      setSearchResult(data)
    } catch (err) {
      setSearchError(err.message || 'Unable to reach official medicine lookup service.')
    } finally {
      setSearching(false)
    }
  }

  const addMedToCheck = name => {
    const cleaned = (name || '').trim()
    if (cleaned.length < 2) return
    if (selectedMeds.some(m => m.toLowerCase() === cleaned.toLowerCase())) return
    setSelectedMeds(prev => [...prev, cleaned].slice(0, 10))
    setMedInput('')
  }

  const handleCheckInteractions = async () => {
    if (selectedMeds.length < 2) {
      setInterError('Add at least two medicine names to check official label interaction text.')
      return
    }
    if (!isLive) {
      setInterError('Sign in with your account to run official drug-interaction checks.')
      return
    }
    setInterError('')
    setCheckingInter(true)
    try {
      const data = await medicineInfoService.checkInteractions(selectedMeds)
      setInterResult(data)
    } catch (err) {
      setInterError(err.message || 'Interaction check failed.')
    } finally {
      setCheckingInter(false)
    }
  }

  const handleScanLabel = async () => {
    if (!labelFile) return
    if (!isLive) {
      setLabelError('Sign in with your account to scan and save medicine labels.')
      return
    }
    setLabelError('')
    setScanning(true)
    try {
      const res = await labelService.scan(labelFile)
      setLatestScan(res)
      setLabelScans(prev => [res, ...prev])
      setLabelFile(null)
      notify({ title: 'Label scanned', message: 'Please verify every extracted field against the physical pack.', type: 'success' })
    } catch (err) {
      setLabelError(err.message || 'Label scan failed.')
    } finally {
      setScanning(false)
    }
  }

  const handleDeleteLabel = async id => {
    try {
      await labelService.remove(id)
      setLabelScans(prev => prev.filter(item => item.id !== id))
      if (latestScan?.id === id) setLatestScan(null)
      notify({ title: 'Label scan deleted', type: 'info' })
    } catch (err) {
      notify({ title: 'Delete failed', message: err.message, type: 'error' })
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('lookup.title')}
        subtitle={t('lookup.subtitle')}
      />

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
        {TABS.map(({ id, labelKey, icon: Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition ${
              tab === id
                ? 'bg-teal-700 text-white shadow-sm'
                : 'bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50 dark:bg-slate-900 dark:text-slate-300 dark:ring-slate-700'
            }`}
          >
            <Icon size={16} />
            {t(labelKey)}
          </button>
        ))}
      </div>

      {tab === 'search' && (
        <div className="space-y-5">
          <Card className="space-y-4">
            <form
              onSubmit={e => {
                e.preventDefault()
                handleSearch()
              }}
              className="flex flex-col gap-3 sm:flex-row"
            >
              <div className="relative flex-1">
                <Search size={17} className="pointer-events-none absolute top-3 left-3.5 text-slate-400" />
                <input
                  type="text"
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  placeholder={t('lookup.searchPlaceholder')}
                  className="h-10 w-full rounded-xl border border-slate-200 bg-white pr-3 pl-10 text-sm outline-none focus:border-teal-500 focus:ring-2 focus:ring-teal-500/20 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
                />
              </div>
              <div className="flex gap-2">
                <VoiceMicButton
                  onTranscript={text => {
                    setQuery(text)
                    handleSearch(text)
                  }}
                  onError={msg => setSearchError(msg)}
                />
                <Button type="submit" loading={searching}>
                  <Search size={15} /> {t('lookup.searchBtn')}
                </Button>
              </div>
            </form>
            <p className="text-xs text-slate-500">
              {t('lookup.officialNote')}
            </p>
            {searchError && <AlertBanner variant="warning">{searchError}</AlertBanner>}
          </Card>

          {searchResult?.resolved_from && (
            <AlertBanner variant="info">
              Matched <strong>{searchResult.resolved_from.original_query}</strong> →{' '}
              <strong>{searchResult.resolved_from.resolved_term}</strong> ({searchResult.resolved_from.resolver}).
            </AlertBanner>
          )}

          {searchResult && searchResult.results?.length === 0 && (
            <EmptyState
              icon={BookOpen}
              title={searchResult.status === 'unavailable' ? t('lookup.serviceUnavailable') : t('lookup.noResultTitle')}
              description={searchResult.note || t('lookup.noResultDesc')}
            />
          )}

          {searchResult?.results?.map(item => (
            <Card key={item.id} className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3 dark:border-slate-800">
                <div>
                  <h3 className="font-display text-lg font-bold text-slate-900 dark:text-white">
                    {item.brand_name || item.generic_name || 'Medicine Label'}
                  </h3>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    {item.generic_name && <span className="font-medium text-teal-700 dark:text-teal-400">Generic: {item.generic_name}</span>}
                    {item.manufacturer && <span>· {item.manufacturer}</span>}
                    {item.last_updated && <span>· Updated: {item.last_updated}</span>}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge status="Info">{item.source_name}</Badge>
                  {item.source_url && (
                    <a
                      href={item.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-teal-700 hover:bg-teal-50 dark:bg-slate-800 dark:text-teal-300"
                    >
                      Official Label <ExternalLink size={12} />
                    </a>
                  )}
                </div>
              </div>

              <div className="grid gap-4 md:grid-cols-2 text-sm">
                {item.description && (
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{t('lookup.description')}</p>
                    <p className="mt-1 text-slate-700 dark:text-slate-300">{item.description}</p>
                  </div>
                )}
                {item.uses && (
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{t('lookup.uses')}</p>
                    <p className="mt-1 text-slate-700 dark:text-slate-300">{item.uses}</p>
                  </div>
                )}
                {item.precautions && (
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{t('lookup.precautions')}</p>
                    <p className="mt-1 text-slate-700 dark:text-slate-300">{item.precautions}</p>
                  </div>
                )}
                {item.side_effects && (
                  <div>
                    <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{t('lookup.sideEffects')}</p>
                    <p className="mt-1 text-slate-700 dark:text-slate-300">{item.side_effects}</p>
                  </div>
                )}
                {item.warnings && (
                  <div className="md:col-span-2 rounded-xl bg-amber-50 p-3 text-amber-950 ring-1 ring-amber-200 dark:bg-amber-950/40 dark:text-amber-100 dark:ring-amber-900">
                    <p className="text-xs font-bold uppercase tracking-wide">{t('lookup.warnings')}</p>
                    <p className="mt-1 text-xs leading-relaxed">{item.warnings}</p>
                  </div>
                )}
                {item.storage && (
                  <div className="md:col-span-2">
                    <p className="text-xs font-bold uppercase tracking-wide text-slate-500">{t('lookup.storage')}</p>
                    <p className="mt-1 text-slate-700 dark:text-slate-300">{item.storage}</p>
                  </div>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}

      {tab === 'interactions' && (
        <div className="space-y-5">
          <AlertBanner variant="warning" title={t('lookup.tabInteractions')}>
            {t('lookup.interactionWarning')}
          </AlertBanner>

          <Card className="space-y-4">
            <form
              onSubmit={e => {
                e.preventDefault()
                addMedToCheck(medInput)
              }}
              className="flex flex-col gap-3 sm:flex-row"
            >
              <input
                type="text"
                value={medInput}
                onChange={e => setMedInput(e.target.value)}
                placeholder={t('lookup.interactionPlaceholder')}
                className="h-10 flex-1 rounded-xl border border-slate-200 bg-white px-3.5 text-sm outline-none focus:border-teal-500 dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
              <Button type="submit" variant="secondary">
                <Plus size={15} /> {t('common.add')}
              </Button>
            </form>

            {medicines.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-xs font-medium text-slate-500">{t('lookup.quickAddMeds')}</span>
                {medicines.slice(0, 8).map(m => (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() => addMedToCheck(m.genericName || m.name)}
                    className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-teal-50 hover:text-teal-700 dark:bg-slate-800 dark:text-slate-300"
                  >
                    + {m.genericName || m.name}
                  </button>
                ))}
              </div>
            )}

            <div className="flex flex-wrap gap-2">
              {selectedMeds.map(med => (
                <span
                  key={med}
                  className="inline-flex items-center gap-1.5 rounded-full bg-teal-50 px-3 py-1 text-xs font-semibold text-teal-800 ring-1 ring-teal-200 dark:bg-teal-950/60 dark:text-teal-200 dark:ring-teal-800"
                >
                  {med}
                  <button type="button" onClick={() => setSelectedMeds(p => p.filter(x => x !== med))}>
                    <X size={13} />
                  </button>
                </span>
              ))}
            </div>

            <div className="flex justify-end">
              <Button loading={checkingInter} disabled={selectedMeds.length < 2} onClick={handleCheckInteractions}>
                <ShieldAlert size={15} /> {t('lookup.checkInteractionsBtn')}
              </Button>
            </div>
            {interError && <AlertBanner variant="error">{interError}</AlertBanner>}
          </Card>

          {interResult && (
            <Card className="space-y-4">
              <h3 className="font-display text-base font-bold text-slate-900 dark:text-white">
                {t('lookup.interactionResultsTitle', { count: interResult.findings?.length || 0 })}
              </h3>
              {interResult.disclaimer && (
                <AlertBanner variant="warning">
                  {interResult.disclaimer}
                </AlertBanner>
              )}
              {interResult.findings?.length > 0 ? (
                <div className="space-y-3">
                  {interResult.findings.map((f, i) => (
                    <div key={i} className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-sm dark:border-amber-900 dark:bg-amber-950/40">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="font-bold text-amber-950 dark:text-amber-200">
                          <AlertTriangle size={14} className="mr-1 inline" />
                          {f.medicine_a} ↔ {f.medicine_b}
                        </p>
                        {f.source_url && (
                          <a href={f.source_url} target="_blank" rel="noopener noreferrer" className="text-xs font-semibold text-teal-700 underline">
                            {f.source_name} <ExternalLink size={11} className="inline" />
                          </a>
                        )}
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-amber-900 dark:text-amber-100">{f.evidence_excerpt}</p>
                      <p className="mt-2 text-xs font-semibold text-amber-950 dark:text-amber-200">{f.recommendation}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-slate-600 dark:text-slate-300">
                  {t('lookup.noInteractionMatch')}
                </p>
              )}

              {interResult.unavailable_medicines?.length > 0 && (
                <AlertBanner variant="info" title={t('lookup.tabInteractions')}>
                  <p>{t('lookup.unavailableRecords', { names: interResult.unavailable_medicines.join(', ') })}</p>
                  <p className="mt-1 text-xs opacity-90">
                    Tip: Enter individual generic drug names (for example, glimepiride, glipizide, or glyburide) rather than drug class names to match official FDA/DailyMed labels.
                  </p>
                </AlertBanner>
              )}
            </Card>
          )}
        </div>
      )}

      {tab === 'labels' && (
        <div className="space-y-5">
          <AlertBanner variant="info" title={t('lookup.tabLabels')}>
            {t('lookup.labelInfoBanner')}
          </AlertBanner>

          <Card className="space-y-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
              <input
                type="file"
                accept="image/jpeg,image/png"
                capture="environment"
                onChange={e => setLabelFile(e.target.files?.[0] || null)}
                className="flex-1 text-sm text-slate-600 file:mr-4 file:rounded-xl file:border-0 file:bg-teal-50 file:px-4 file:py-2 file:text-xs file:font-semibold file:text-teal-800 hover:file:bg-teal-100"
              />
              <Button loading={scanning} disabled={!labelFile} onClick={handleScanLabel}>
                <UploadIcon size={15} /> {t('lookup.scanLabelBtn')}
              </Button>
            </div>
            {labelPreviewUrl && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-900">
                <img src={labelPreviewUrl} alt={labelFile?.name || 'Label preview'} className="mx-auto max-h-56 rounded-lg object-contain" />
              </div>
            )}
            {labelError && <AlertBanner variant="error">{labelError}</AlertBanner>}
          </Card>

          {latestScan && (
            <Card className="space-y-3 border-teal-200 dark:border-teal-800">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="font-display text-base font-bold text-slate-900 dark:text-white">{t('lookup.latestScan')}: {latestScan.original_filename}</h3>
                <div className="flex items-center gap-2">
                  <Badge status="Needs Review">{t('lookup.verifyPackBadge')}</Badge>
                  <Button
                    size="sm"
                    onClick={() =>
                      setAddModalMed({
                        name: latestScan.extracted_fields?.medicine_name || '',
                        dosage: latestScan.extracted_fields?.strength || '',
                        notes: latestScan.extracted_fields?.batch_number
                          ? `Batch: ${latestScan.extracted_fields.batch_number}`
                          : '',
                      })
                    }
                  >
                    <Plus size={14} /> {t('medicines.addMedicine')}
                  </Button>
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-3 text-xs">
                {[
                  [t('lookup.fieldMedName'), latestScan.extracted_fields?.medicine_name],
                  [t('lookup.fieldStrength'), latestScan.extracted_fields?.strength],
                  [t('lookup.fieldManufacturer'), latestScan.extracted_fields?.manufacturer],
                  [t('lookup.fieldExpiry'), latestScan.extracted_fields?.expiry_date_text],
                  [t('lookup.fieldBatch'), latestScan.extracted_fields?.batch_number],
                  [t('lookup.fieldStorage'), latestScan.extracted_fields?.storage_instructions],
                ].map(([label, val]) => (
                  <div key={label} className="rounded-xl bg-slate-50 p-3 dark:bg-slate-900">
                    <p className="font-semibold text-slate-500">{label}</p>
                    <p className="mt-1 font-medium text-slate-900 dark:text-white">{val || t('lookup.notDetected')}</p>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {labelScans.length > 0 && (
            <Card className="space-y-3">
              <h3 className="font-display text-sm font-bold text-slate-900 dark:text-white">{t('lookup.recentScans', { count: labelScans.length })}</h3>
              <div className="divide-y divide-slate-100 dark:divide-slate-800">
                {labelScans.map(sc => (
                  <div key={sc.id} className="flex items-center justify-between gap-3 py-2.5 text-xs">
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-slate-900 dark:text-white">{sc.extracted_fields?.medicine_name || sc.original_filename}</p>
                      <p className="text-slate-500">
                        {sc.extracted_fields?.strength || 'Strength N/A'} · Batch: {sc.extracted_fields?.batch_number || 'N/A'} · Exp: {sc.extracted_fields?.expiry_date_text || 'N/A'}
                      </p>
                    </div>
                    <Button size="sm" variant="ghost" onClick={() => handleDeleteLabel(sc.id)}>
                      <Trash2 size={14} className="text-rose-500" />
                    </Button>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}
      <MedicineModal
        open={Boolean(addModalMed)}
        isLive={isLive}
        onClose={() => setAddModalMed(null)}
        initialMedicine={addModalMed}
        onSave={async payload => {
          await addMedicine(payload)
          setAddModalMed(null)
        }}
      />
    </div>
  )
}
