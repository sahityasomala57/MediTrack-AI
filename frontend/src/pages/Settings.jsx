import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  User,
  Shield,
  Bell,
  Palette,
  Camera,
  Trash2,
  LogOut,
  CheckCircle2,
  AlertCircle,
  Sun,
  Moon,
  Monitor,
  RotateCcw,
  KeyRound,
  Info,
  Users,
  Plus,
  Edit3,
} from 'lucide-react'
import {
  AlertBanner,
  Avatar,
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Field,
  Modal,
  PageHeader,
  SelectField,
  ToggleSwitch,
} from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useTheme } from '../context/ThemeContext'
import { useAppData } from '../context/AppDataContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { LanguageSwitcher } from '../components/ui/LanguageSwitcher'
import { authService } from '../services/api'
import { accountService, pushService } from '../services/platformService'
import { APP_NAME, APP_VERSION, TIMEZONES } from '../lib/constants'
import { formatDate } from '../lib/utils'

const SECTIONS = [
  { id: 'profile', labelKey: 'settings.secProfile', icon: User },
  { id: 'family', labelKey: 'settings.secFamily', icon: Users },
  { id: 'security', labelKey: 'settings.secSecurity', icon: Shield },
  { id: 'notifications', labelKey: 'settings.secNotifications', icon: Bell },
  { id: 'app', labelKey: 'settings.secApp', icon: Palette },
]

export default function Settings() {
  const {
    profile,
    isDemo,
    isLive,
    authMode,
    session,
    configStatus,
    backendProfileStatus,
    backendProfileError,
    preferences,
    updateProfile,
    updatePreferences,
    requestPasswordReset,
    resendVerificationEmail,
    signOut,
  } = useAuth()
  const { theme, setTheme } = useTheme()
  const { resetDemoData } = useAppData()
  const { notify } = useToast()
  const { t, lang, setLanguage } = useTranslation()
  const navigate = useNavigate()
  const fileInputRef = useRef(null)

  const [activeSection, setActiveSection] = useState('profile')
  const [form, setForm] = useState({
    fullName: '',
    phone: '',
    dateOfBirth: '',
    avatarUrl: '',
    allergies: '',
    healthConditions: '',
    autoDecrementStock: false,
  })
  const [savingProfile, setSavingProfile] = useState(false)
  const [profileError, setProfileError] = useState('')
  const [schedulePrefs, setSchedulePrefs] = useState({
    timezone: 'Asia/Kolkata',
    morning: '08:00',
    afternoon: '13:00',
    evening: '20:00',
    bedtime: '22:00',
  })
  const [savingSchedulePrefs, setSavingSchedulePrefs] = useState(false)
  const [schedulePrefsError, setSchedulePrefsError] = useState('')
  const [resetLoading, setResetLoading] = useState(false)
  const [verifyLoading, setVerifyLoading] = useState(false)
  const [confirmResetDemo, setConfirmResetDemo] = useState(false)

  // Family Profiles (Live FastAPI /family-profiles CRUD)
  const [familyProfiles, setFamilyProfiles] = useState([])
  const [familyLoading, setFamilyLoading] = useState(false)
  const [familyModalOpen, setFamilyModalOpen] = useState(false)
  const [editingFamily, setEditingFamily] = useState(null)
  const [deletingFamily, setDeletingFamily] = useState(null)
  const [familySaving, setFamilySaving] = useState(false)
  const [familyError, setFamilyError] = useState('')
  const [familyForm, setFamilyForm] = useState({
    full_name: '',
    relationship: '',
    date_of_birth: '',
    gender: '',
    phone_number: '',
  })

  const loadFamilyProfiles = async () => {
    if (!isLive || !configStatus.isApiConfigured) return
    setFamilyLoading(true)
    try {
      const list = await authService.listFamilyProfiles()
      setFamilyProfiles(Array.isArray(list) ? list : [])
    } catch {
      setFamilyProfiles([])
    } finally {
      setFamilyLoading(false)
    }
  }

  useEffect(() => {
    setSchedulePrefs({
      timezone: profile?.preferredTimezone || preferences.timezone || 'Asia/Kolkata',
      morning: profile?.reminderTimes?.morning || '08:00',
      afternoon: profile?.reminderTimes?.afternoon || '13:00',
      evening: profile?.reminderTimes?.evening || '20:00',
      bedtime: profile?.reminderTimes?.bedtime || '22:00',
    })
  }, [profile?.preferredTimezone, profile?.reminderTimes, preferences.timezone])

  useEffect(() => {
    if (activeSection === 'family' && isLive) {
      loadFamilyProfiles()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSection, isLive])

  const openFamilyModal = (item = null) => {
    setEditingFamily(item)
    setFamilyError('')
    setFamilyForm({
      full_name: item?.full_name || '',
      relationship: item?.relationship || '',
      date_of_birth: item?.date_of_birth || '',
      gender: item?.gender || '',
      phone_number: item?.phone_number || '',
    })
    setFamilyModalOpen(true)
  }

  const handleSaveFamily = async e => {
    e.preventDefault()
    setFamilyError('')
    if (familyForm.full_name.trim().length < 2) return setFamilyError('Full name must be at least 2 characters.')
    if (familyForm.relationship.trim().length < 2) return setFamilyError('Relationship must be at least 2 characters.')
    setFamilySaving(true)
    try {
      const payload = {
        full_name: familyForm.full_name.trim(),
        relationship: familyForm.relationship.trim(),
        date_of_birth: familyForm.date_of_birth || null,
        gender: familyForm.gender.trim() || null,
        phone_number: familyForm.phone_number.trim() || null,
      }
      if (editingFamily) {
        await authService.updateFamilyProfile(editingFamily.id, payload)
        notify({ title: 'Family profile updated', type: 'success' })
      } else {
        await authService.createFamilyProfile(payload)
        notify({ title: 'Family profile created', type: 'success' })
      }
      setFamilyModalOpen(false)
      await loadFamilyProfiles()
    } catch (err) {
      setFamilyError(err.message || 'Could not save family profile.')
    } finally {
      setFamilySaving(false)
    }
  }

  useEffect(() => {
    if (!profile) return
    setForm({
      fullName: profile.fullName || '',
      phone: profile.phone || '',
      dateOfBirth: profile.dateOfBirth || '',
      avatarUrl: profile.avatarUrl || '',
      allergies: profile.allergies || '',
      healthConditions: profile.healthConditions || '',
      autoDecrementStock: Boolean(profile.autoDecrementStock),
    })
  }, [profile])

  const handleAvatarUpload = e => {
    const file = e.target.files?.[0]
    if (!file) return
    if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
      notify({ title: 'Unsupported image', message: 'Choose JPG, PNG, or WebP.', type: 'error' })
      return
    }
    if (file.size > 500 * 1024) {
      notify({ title: 'Photo too large', message: 'Maximum 500 KB.', type: 'error' })
      return
    }
    const reader = new FileReader()
    reader.onload = () => {
      setForm(prev => ({ ...prev, avatarUrl: String(reader.result || '') }))
      notify({ title: 'Photo ready', message: 'Save Profile to apply (Demo only).', type: 'info' })
    }
    reader.readAsDataURL(file)
  }

  const handleSaveProfile = async e => {
    e.preventDefault()
    setProfileError('')
    if (form.fullName.trim().length < 2) {
      setProfileError('Full name must be at least 2 characters.')
      return
    }
    setSavingProfile(true)
    try {
      const result = await updateProfile({
        fullName: form.fullName.trim(),
        phone: form.phone.trim(),
        dateOfBirth: form.dateOfBirth,
        avatarUrl: form.avatarUrl,
        allergies: form.allergies,
        healthConditions: form.healthConditions,
        autoDecrementStock: form.autoDecrementStock,
      })
      notify({
        title: 'Profile updated',
        message:
          result.savedTo === 'backend'
            ? 'Your profile changes have been saved.'
            : 'Saved locally in Demo Preview.',
        type: 'success',
      })
    } catch (err) {
      setProfileError(err.message)
      notify({ title: 'Save failed', message: err.message, type: 'error' })
    } finally {
      setSavingProfile(false)
    }
  }

  const handlePasswordReset = async () => {
    if (!isLive || !profile?.email) return
    setResetLoading(true)
    try {
      await requestPasswordReset(profile.email)
      notify({ title: 'Password reset link sent', message: `Check ${profile.email}.`, type: 'success' })
    } catch (err) {
      notify({ title: 'Could not send reset link', message: err.message, type: 'error' })
    } finally {
      setResetLoading(false)
    }
  }

  const handleResendVerification = async () => {
    if (!isLive || !profile?.email) return
    setVerifyLoading(true)
    try {
      await resendVerificationEmail(profile.email)
      notify({ title: 'Verification email resent', type: 'success' })
    } catch (err) {
      notify({ title: 'Resend failed', message: err.message, type: 'error' })
    } finally {
      setVerifyLoading(false)
    }
  }

  const handleLogout = async () => {
    try {
      await signOut()
      navigate('/login')
    } catch (err) {
      notify({ title: 'Logout failed', message: err.message, type: 'error' })
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('settings.title')}
        subtitle={t('settings.subtitle')}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
      />

      <div className="grid gap-6 lg:grid-cols-[240px_1fr]">
        <nav aria-label={t('settings.sectionsLabel')} className="card h-fit space-y-1 p-2.5 lg:sticky lg:top-24">
          {SECTIONS.map(({ id, labelKey, icon: Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setActiveSection(id)}
              className={`flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left text-sm font-medium transition ${
                activeSection === id
                  ? 'bg-teal-50 text-teal-800 dark:bg-teal-950/60 dark:text-teal-200'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              <Icon size={17} />
              <span>{t(labelKey)}</span>
            </button>
          ))}
        </nav>

        <div className="space-y-6">
          {activeSection === 'profile' && (
            <Card className="space-y-6">
              <div>
                <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">{t('settings.personalTitle')}</h2>
                <p className="mt-0.5 text-sm text-slate-500">
                  {t('settings.personalDesc')}
                </p>
              </div>

              {isLive && backendProfileStatus === 'unavailable' && (
                <AlertBanner variant="warning" title={t('settings.profileSyncUnavailable')}>
                  {backendProfileError || t('errors.serverError')}
                </AlertBanner>
              )}

              {profileError && <AlertBanner variant="error">{profileError}</AlertBanner>}

              <div className="flex flex-wrap items-center gap-5 rounded-2xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-900/50">
                <Avatar name={form.fullName} src={isDemo ? form.avatarUrl : ''} size="xl" />
                <div className="space-y-1.5">
                  <p className="text-sm font-semibold text-slate-900 dark:text-white">{t('settings.profilePhoto')}</p>
                  {isDemo ? (
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" variant="secondary" onClick={() => fileInputRef.current?.click()}>
                        <Camera size={14} /> Upload photo
                      </Button>
                      {form.avatarUrl && (
                        <Button size="sm" variant="ghost" onClick={() => setForm(p => ({ ...p, avatarUrl: '' }))}>
                          <Trash2 size={14} /> Remove
                        </Button>
                      )}
                      <input ref={fileInputRef} type="file" accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={handleAvatarUpload} />
                    </div>
                  ) : (
                    <p className="text-xs text-slate-500">
                      Initials avatar is displayed automatically for your account.
                    </p>
                  )}
                </div>
              </div>

              <form onSubmit={handleSaveProfile} className="space-y-4">
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field
                    label={t('settings.fullName')}
                    required
                    value={form.fullName}
                    onChange={e => setForm(p => ({ ...p, fullName: e.target.value }))}
                  />
                  <Field
                    label={t('settings.email')}
                    type="email"
                    value={profile?.email || ''}
                    disabled
                  />
                  <Field
                    label={t('settings.phone')}
                    type="tel"
                    placeholder="+91 98765 43210"
                    value={form.phone}
                    onChange={e => setForm(p => ({ ...p, phone: e.target.value }))}
                  />
                  <Field
                    label={t('settings.allergies')}
                    placeholder="e.g., Penicillin"
                    value={form.allergies}
                    onChange={e => setForm(p => ({ ...p, allergies: e.target.value }))}
                  />
                  <Field
                    label={t('settings.conditions')}
                    placeholder="e.g., Hypertension"
                    value={form.healthConditions}
                    onChange={e => setForm(p => ({ ...p, healthConditions: e.target.value }))}
                  />
                </div>
                {isLive && (
                  <div className="rounded-xl border border-slate-200 p-3.5 dark:border-slate-800">
                    <ToggleSwitch
                      checked={form.autoDecrementStock}
                      onChange={val => setForm(p => ({ ...p, autoDecrementStock: val }))}
                      label={t('settings.autoDecrementLabel')}
                      description={t('settings.autoDecrementDesc')}
                    />
                  </div>
                )}
                <div className="flex justify-end border-t border-slate-100 pt-4 dark:border-slate-800">
                  <Button type="submit" loading={savingProfile}>{t('settings.saveProfile')}</Button>
                </div>
              </form>
            </Card>
          )}

          {activeSection === 'family' && (
            <Card className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">Family Profiles</h2>
                  <p className="mt-0.5 text-sm text-slate-500">
                    Organize medication records for family members under your account.
                  </p>
                </div>
                {isLive && (
                  <Button size="sm" onClick={() => openFamilyModal()}>
                    <Plus size={14} /> Add Member
                  </Button>
                )}
              </div>

              {!isLive ? (
                <AlertBanner variant="info" title="Available with live account">
                  Sign in with your account to create, edit, and manage family member profiles.
                </AlertBanner>
              ) : familyLoading ? (
                <p className="py-6 text-center text-sm text-slate-500">Loading family profiles...</p>
              ) : familyProfiles.length === 0 ? (
                <EmptyState
                  icon={Users}
                  title="No family profiles yet"
                  description="Add a parent, spouse, or child to organize records under your account."
                  action={<Button size="sm" onClick={() => openFamilyModal()}><Plus size={14} /> Add first member</Button>}
                />
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  {familyProfiles.map(member => (
                    <div key={member.id} className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-center gap-3">
                          <Avatar name={member.full_name} size="sm" />
                          <div>
                            <p className="text-sm font-bold text-slate-900 dark:text-white">{member.full_name}</p>
                            <p className="text-xs text-slate-500">{member.relationship}</p>
                          </div>
                        </div>
                        <div className="flex gap-1">
                          <button
                            type="button"
                            aria-label={`Edit ${member.full_name}`}
                            onClick={() => openFamilyModal(member)}
                            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-teal-700 dark:hover:bg-slate-800"
                          >
                            <Edit3 size={14} />
                          </button>
                          <button
                            type="button"
                            aria-label={`Delete ${member.full_name}`}
                            onClick={() => setDeletingFamily(member)}
                            className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 dark:hover:bg-rose-950"
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </div>
                      <dl className="mt-3 space-y-1 text-xs text-slate-500">
                        {member.date_of_birth && <div>DOB: {formatDate(member.date_of_birth)}</div>}
                        {member.gender && <div>Gender: {member.gender}</div>}
                        {member.phone_number && <div>Phone: {member.phone_number}</div>}
                      </dl>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}

          {activeSection === 'security' && (
            <Card className="space-y-5">
              <div>
                <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">{t('settings.securityTitle')}</h2>
                <p className="mt-0.5 text-sm text-slate-500">
                  Manage email verification, password recovery, and active sign-in sessions.
                </p>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="flex items-start gap-3">
                  {profile?.emailVerified ? (
                    <CheckCircle2 size={20} className="mt-0.5 text-emerald-600" />
                  ) : (
                    <AlertCircle size={20} className="mt-0.5 text-amber-600" />
                  )}
                  <div>
                    <p className="text-sm font-semibold">{t('settings.emailVerificationStatus')}</p>
                    <p className="text-xs text-slate-500">
                      {isDemo
                        ? 'Demo Preview — not verified with Supabase.'
                        : profile?.emailVerified
                          ? `${profile.email} is verified.`
                          : `${profile?.email} is pending verification.`}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge status={profile?.emailVerified ? 'Verified' : 'Unverified'} dot>
                    {isDemo ? 'Demo Only' : profile?.emailVerified ? 'Verified' : 'Unverified'}
                  </Badge>
                  {isLive && !profile?.emailVerified && (
                    <Button size="sm" variant="secondary" loading={verifyLoading} onClick={handleResendVerification}>
                      Resend
                    </Button>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="flex items-start gap-3">
                  <KeyRound size={20} className="mt-0.5 text-teal-700 dark:text-teal-400" />
                  <div>
                    <p className="text-sm font-semibold">{t('settings.changeResetPassword')}</p>
                    <p className="text-xs text-slate-500">
                      {isLive ? 'Sends a secure password recovery email to your verified address.' : 'Unavailable in Demo Preview.'}
                    </p>
                  </div>
                </div>
                <Button size="sm" variant="secondary" disabled={!isLive} loading={resetLoading} onClick={handlePasswordReset}>
                  Send reset link
                </Button>
              </div>

              <dl className="grid gap-3 rounded-2xl bg-slate-50 p-4 text-xs sm:grid-cols-2 dark:bg-slate-900/50">
                <div><dt className="text-slate-500">{t('settings.accountMode')}</dt><dd className="mt-0.5 font-semibold">{isDemo ? t('status.Demo') : t('status.Verified')}</dd></div>
                <div><dt className="text-slate-500">{t('settings.sessionStatus')}</dt><dd className="mt-0.5 font-semibold">{isDemo ? t('status.Demo') : backendProfileStatus === 'loaded' ? t('medicines.statusActive') : backendProfileStatus}</dd></div>
                <div><dt className="text-slate-500">{t('settings.sessionExpires')}</dt><dd className="mt-0.5 font-semibold">{session?.expires_at ? formatDateLocale(new Date(session.expires_at * 1000)) : '—'}</dd></div>
              </dl>

              <div className="flex justify-end border-t border-slate-100 pt-4 dark:border-slate-800">
                <Button variant="danger-outline" onClick={handleLogout}>
                  <LogOut size={15} />
                  {isDemo ? 'Exit Demo Preview' : 'Sign out'}
                </Button>
              </div>
            </Card>
          )}

          {activeSection === 'notifications' && (
            <Card className="space-y-6">
              <div>
                <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">Reminder Schedule &amp; Notifications</h2>
                <p className="mt-0.5 text-sm text-slate-500">
                  Configure your default Morning, Afternoon, Evening, and Bedtime clock times used when confirmed prescriptions automatically generate reminders.
                </p>
              </div>

              {schedulePrefsError && <AlertBanner variant="error">{schedulePrefsError}</AlertBanner>}

              <div className="rounded-2xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">Default Slot Reminder Times</h3>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Applied automatically to confirmed frequency patterns (e.g., 1-0-1 uses Morning and Evening; 0-1-0 uses Afternoon). Prescriptions never invent clock times.
                    </p>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      setSchedulePrefs(prev => ({
                        ...prev,
                        morning: '08:00',
                        afternoon: '13:00',
                        evening: '20:00',
                        bedtime: '22:00',
                      }))
                    }
                  >
                    <RotateCcw size={13} />
                    Defaults
                  </Button>
                </div>

                <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  {[
                    { key: 'morning', label: 'Morning', hint: '1-0-0 / Once daily' },
                    { key: 'afternoon', label: 'Afternoon', hint: '0-1-0 / Midday' },
                    { key: 'evening', label: 'Evening', hint: '0-0-1 / Twice EV' },
                    { key: 'bedtime', label: 'Bedtime', hint: 'HS / Nighttime' },
                  ].map(slot => (
                    <label
                      key={slot.key}
                      className="flex flex-col gap-1.5 rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-900/60"
                    >
                      <span className="text-xs font-bold text-slate-800 dark:text-slate-100">{slot.label}</span>
                      <input
                        type="time"
                        value={schedulePrefs[slot.key]}
                        onChange={e =>
                          setSchedulePrefs(prev => ({ ...prev, [slot.key]: e.target.value }))
                        }
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm font-semibold tabular-nums text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                      />
                      <span className="text-[11px] text-slate-500">{slot.hint}</span>
                    </label>
                  ))}
                </div>

                <div className="mt-4 flex flex-wrap items-end justify-between gap-4 border-t border-slate-100 pt-4 dark:border-slate-800">
                  <div className="w-full max-w-sm">
                    <SelectField
                      label={t('settings.preferredTimezone')}
                      options={TIMEZONES}
                      value={schedulePrefs.timezone}
                      onChange={e =>
                        setSchedulePrefs(prev => ({ ...prev, timezone: e.target.value }))
                      }
                    />
                  </div>
                  <Button
                    type="button"
                    loading={savingSchedulePrefs}
                    onClick={async () => {
                      setSchedulePrefsError('')
                      setSavingSchedulePrefs(true)
                      try {
                        await updateProfile({
                          preferredTimezone: schedulePrefs.timezone,
                          reminderTimes: {
                            morning: schedulePrefs.morning,
                            afternoon: schedulePrefs.afternoon,
                            evening: schedulePrefs.evening,
                            bedtime: schedulePrefs.bedtime,
                          },
                        })
                        await updatePreferences({
                          timezone: schedulePrefs.timezone,
                          reminderTimes: {
                            morning: schedulePrefs.morning,
                            afternoon: schedulePrefs.afternoon,
                            evening: schedulePrefs.evening,
                            bedtime: schedulePrefs.bedtime,
                          },
                        })
                        notify({
                          title: 'Schedule preferences saved',
                          message: isLive
                            ? 'Default reminder slot times and timezone saved to your account.'
                            : 'Default reminder slot times updated for Demo Preview.',
                          type: 'success',
                        })
                      } catch (err) {
                        setSchedulePrefsError(err.message || 'Unable to save reminder slot times.')
                      } finally {
                        setSavingSchedulePrefs(false)
                      }
                    }}
                  >
                    Save Slot Times &amp; Timezone
                  </Button>
                </div>
              </div>

              <AlertBanner variant="info" title={t('settings.inAppAlertsTitle')}>
                {t('settings.slotTimesDesc')}
              </AlertBanner>
              <div className="space-y-5 divide-y divide-slate-100 dark:divide-slate-800">
                <ToggleSwitch
                  checked={preferences.inAppReminders}
                  onChange={val => updatePreferences({ inAppReminders: val })}
                  label={t('settings.inAppReminderHighlights')}
                  description="Highlight due and upcoming doses inside MediTrack AI."
                />
                <div className="pt-5">
                  <ToggleSwitch
                    checked={preferences.soundAlert}
                    onChange={val => updatePreferences({ soundAlert: val })}
                    label={t('settings.soundAlertCue')}
                    description="Browser session preference."
                  />
                </div>
              </div>

              {isLive && (
                <div className="space-y-3 border-t border-slate-100 pt-5 dark:border-slate-800">
                  <h3 className="text-sm font-bold text-slate-900 dark:text-white">{t('settings.webPushClosedLabel')}</h3>
                  <p className="text-xs text-slate-500">
                    Web Push requires HTTPS, a service worker, and server-side VAPID keys. In-app notifications and server scheduling remain active even without push.
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={async () => {
                        try {
                          const cfg = await pushService.getConfig()
                          if (!cfg.web_push_available || !cfg.vapid_public_key) {
                            notify({
                              title: 'Web Push not configured on server',
                              message: cfg.reason || 'VAPID keys are not set yet. In-app notifications remain active.',
                              type: 'warning',
                            })
                            return
                          }
                          const perm = await Notification.requestPermission()
                          if (perm !== 'granted') {
                            notify({ title: 'Notification permission denied', type: 'warning' })
                            return
                          }
                          const reg = await navigator.serviceWorker.ready
                          const sub = await reg.pushManager.subscribe({
                            userVisibleOnly: true,
                            applicationServerKey: cfg.vapid_public_key,
                          })
                          await pushService.subscribe(sub.toJSON())
                          notify({ title: 'Push notifications enabled', type: 'success' })
                        } catch (err) {
                          notify({ title: 'Push setup failed', message: err.message, type: 'error' })
                        }
                      }}
                    >
                      Enable Web Push
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        try {
                          const reg = await navigator.serviceWorker?.ready
                          const sub = await reg?.pushManager?.getSubscription()
                          if (sub) {
                            await pushService.unsubscribe(sub.endpoint)
                            await sub.unsubscribe()
                            notify({ title: 'Push notifications disabled', type: 'info' })
                          } else {
                            notify({ title: 'No active push subscription found', type: 'info' })
                          }
                        } catch (err) {
                          notify({ title: 'Unsubscribe failed', message: err.message, type: 'error' })
                        }
                      }}
                    >
                      Unsubscribe
                    </Button>
                  </div>
                </div>
              )}
            </Card>
          )}

          {activeSection === 'app' && (
            <div className="space-y-6">
              <Card className="space-y-4">
                <div>
                  <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">{t('settings.languageSectionTitle')}</h2>
                  <p className="mt-0.5 text-xs text-slate-500">{t('settings.languageSectionDesc')}</p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <LanguageSwitcher />
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={async () => {
                      await setLanguage(lang, { persist: true })
                      notify({ title: t('common.save'), type: 'success' })
                    }}
                  >
                    {t('settings.saveLanguageBtn')}
                  </Button>
                </div>
              </Card>

              <Card className="space-y-5">
                <h2 className="font-display text-lg font-bold text-slate-900 dark:text-white">{t('settings.themeTitle')}</h2>
                <div className="grid gap-3 sm:grid-cols-3">
                  {[
                    { id: 'light', label: t('settings.themeLight'), icon: Sun, desc: 'Light' },
                    { id: 'dark', label: t('settings.themeDark'), icon: Moon, desc: 'Dark' },
                    { id: 'system', label: t('settings.themeSystem'), icon: Monitor, desc: 'System' },
                  ].map(({ id, label, icon: Icon }) => (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setTheme(id)}
                      className={`flex flex-col items-start gap-2 rounded-2xl border p-4 text-left transition ${
                        theme === id
                          ? 'border-teal-600 bg-teal-50/70 ring-2 ring-teal-500/20 dark:border-teal-500 dark:bg-teal-950/40'
                          : 'border-slate-200 hover:border-teal-200 dark:border-slate-700'
                      }`}
                    >
                      <Icon size={18} className={theme === id ? 'text-teal-700 dark:text-teal-300' : 'text-slate-500'} />
                      <div>
                        <p className="text-sm font-semibold">{label}</p>
                        <p className="text-xs text-slate-500">{desc}</p>
                      </div>
                    </button>
                  ))}
                </div>
              </Card>

              <Card className="space-y-4">
                <div className="flex items-center gap-2">
                  <Info size={18} className="text-teal-700 dark:text-teal-400" />
                  <h2 className="font-display text-lg font-bold">{t('settings.connectionInfo')}</h2>
                </div>
                <dl className="grid gap-3 rounded-2xl bg-slate-50 p-4 text-xs sm:grid-cols-2 dark:bg-slate-900/50">
                  <div><dt className="text-slate-500">{t('settings.applicationLabel')}</dt><dd className="mt-0.5 font-semibold">{APP_NAME} ({APP_VERSION})</dd></div>
                  <div><dt className="text-slate-500">{t('settings.accountExperience')}</dt><dd className="mt-1"><Badge status={authMode === 'demo' ? 'Demo' : 'Verified'} dot>{authMode === 'demo' ? t('status.Demo') : t('status.Verified')}</Badge></dd></div>
                </dl>

                {isLive && (
                  <div className="space-y-3 border-t border-slate-100 pt-4 dark:border-slate-800">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">{t('settings.privacyTitle')}</h3>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={async () => {
                          try {
                            const exported = await accountService.exportData()
                            const blob = new Blob([JSON.stringify(exported, null, 2)], { type: 'application/json' })
                            const url = URL.createObjectURL(blob)
                            const a = document.createElement('a')
                            a.href = url
                            a.download = `meditrack-data-export-${new Date().toISOString().slice(0, 10)}.json`
                            a.click()
                            URL.revokeObjectURL(url)
                            notify({ title: t('settings.exportDataBtn'), type: 'success' })
                          } catch (err) {
                            notify({ title: 'Export failed', message: err.message, type: 'error' })
                          }
                        }}
                      >
                        {t('settings.exportDataBtn')}
                      </Button>
                      <Button
                        size="sm"
                        variant="danger-outline"
                        onClick={async () => {
                          const typed = window.prompt(t('settings.deleteAccountPrompt'))
                          if (typed !== 'DELETE') return
                          try {
                            await accountService.deleteAccount()
                            notify({ title: t('settings.deleteAccountBtn'), type: 'info' })
                            await signOut()
                            navigate('/login')
                          } catch (err) {
                            notify({ title: 'Deletion failed', message: err.message, type: 'error' })
                          }
                        }}
                      >
                        <Trash2 size={14} /> {t('settings.deleteAccountBtn')}
                      </Button>
                    </div>
                  </div>
                )}

                {isDemo && (
                  <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4 dark:border-slate-800">
                    <p className="text-xs text-slate-500">{t('settings.restoreSampleDesc')}</p>
                    <Button variant="secondary" size="sm" onClick={() => setConfirmResetDemo(true)}>
                      <RotateCcw size={14} /> Reset Demo Data
                    </Button>
                  </div>
                )}
              </Card>
            </div>
          )}
        </div>
      </div>

      <Modal
        open={familyModalOpen}
        onClose={() => setFamilyModalOpen(false)}
        title={editingFamily ? `Edit ${editingFamily.full_name}` : 'Add Family Member'}
        footer={
          <>
            <Button variant="secondary" onClick={() => setFamilyModalOpen(false)} disabled={familySaving}>{t('common.cancel')}</Button>
            <Button type="submit" form="family-profile-form" loading={familySaving}>
              {editingFamily ? t('common.save') : t('settings.addMember')}
            </Button>
          </>
        }
      >
        <form id="family-profile-form" onSubmit={handleSaveFamily} className="space-y-4">
          {familyError && <AlertBanner variant="error">{familyError}</AlertBanner>}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('settings.fullName')} required value={familyForm.full_name} onChange={e => setFamilyForm(p => ({ ...p, full_name: e.target.value }))} />
            <Field label={t('settings.fieldRelationship')} required placeholder="e.g., Mother, Spouse" value={familyForm.relationship} onChange={e => setFamilyForm(p => ({ ...p, relationship: e.target.value }))} />
            <Field label={t('settings.fieldDobOptional')} type="date" value={familyForm.date_of_birth} onChange={e => setFamilyForm(p => ({ ...p, date_of_birth: e.target.value }))} />
            <Field label={t('settings.fieldGenderOptional')} placeholder={t('common.optional')} value={familyForm.gender} onChange={e => setFamilyForm(p => ({ ...p, gender: e.target.value }))} />
          </div>
          <Field label={t('settings.fieldPhoneOptional')} type="tel" value={familyForm.phone_number} onChange={e => setFamilyForm(p => ({ ...p, phone_number: e.target.value }))} />
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(deletingFamily)}
        onClose={() => setDeletingFamily(null)}
        onConfirm={async () => {
          if (!deletingFamily) return
          try {
            await authService.deleteFamilyProfile(deletingFamily.id)
            notify({ title: 'Family profile deleted', type: 'info' })
            await loadFamilyProfiles()
          } catch (err) {
            notify({ title: 'Delete failed', message: err.message, type: 'error' })
          } finally {
            setDeletingFamily(null)
          }
        }}
        title={`Delete ${deletingFamily?.full_name || 'profile'}?`}
        message="This permanently removes this family member profile from your account."
        confirmLabel="Delete profile"
      />

      <ConfirmDialog
        open={confirmResetDemo}
        onClose={() => setConfirmResetDemo(false)}
        onConfirm={() => {
          resetDemoData()
          setConfirmResetDemo(false)
        }}
        title={t('settings.resetDemoTitle')}
        message={t('settings.restoreSampleDesc')}
        confirmLabel={t('common.reset')}
      />
    </div>
  )
}
