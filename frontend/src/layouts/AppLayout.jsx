import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  LayoutDashboard,
  FileUp,
  Pill,
  BellRing,
  Bot,
  BarChart3,
  Settings,
  Menu,
  X,
  LogOut,
  ShieldCheck,
  FlaskConical,
  AlertCircle,
  CheckCheck,
  RefreshCw,
  BookOpen,
  CalendarDays,
} from 'lucide-react'
import { Avatar, Badge, Button, Logo } from '../components/ui'
import { LanguageSwitcher } from '../components/ui/LanguageSwitcher'
import { DemoBanner } from '../components/DemoBanner'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { formatTimestamp } from '../lib/utils'

const NAV_ITEMS = [
  { to: '/', labelKey: 'nav.dashboard', icon: LayoutDashboard, end: true },
  { to: '/upload', labelKey: 'nav.upload', icon: FileUp },
  { to: '/medicines', labelKey: 'nav.medicines', icon: Pill },
  { to: '/medicine-info', labelKey: 'nav.medicineInfo', icon: BookOpen },
  { to: '/reminders', labelKey: 'nav.reminders', icon: BellRing },
  { to: '/appointments', labelKey: 'nav.appointments', icon: CalendarDays },
  { to: '/assistant', labelKey: 'nav.assistant', icon: Bot },
  { to: '/reports', labelKey: 'nav.reports', icon: BarChart3 },
]

const MOBILE_TABS = [
  { to: '/', labelKey: 'nav.mobileHome', icon: LayoutDashboard, end: true },
  { to: '/medicines', labelKey: 'nav.mobileMeds', icon: Pill },
  { to: '/reminders', labelKey: 'nav.mobileSchedule', icon: BellRing },
  { to: '/upload', labelKey: 'nav.mobileScan', icon: FileUp },
  { to: '/assistant', labelKey: 'nav.mobileAi', icon: Bot },
]

const PAGE_TITLE_KEYS = {
  '/': 'nav.dashboard',
  '/upload': 'nav.upload',
  '/medicines': 'nav.medicines',
  '/medicine-info': 'nav.medicineInfo',
  '/reminders': 'nav.reminders',
  '/appointments': 'nav.appointments',
  '/assistant': 'nav.assistant',
  '/reports': 'nav.reports',
  '/settings': 'nav.settings',
}

export default function AppLayout() {
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [notifOpen, setNotifOpen] = useState(false)
  const [checkingDue, setCheckingDue] = useState(false)

  const { profile, authMode, isDemo, isLive, signOut, backendProfileStatus } = useAuth()
  const {
    todaySchedule,
    apiError,
    dataLoading,
    notifications,
    unreadCount,
    generateDueNotifications,
    markNotificationRead,
    refreshLiveData,
  } = useAppData()
  const { notify } = useToast()
  const { t, formatDateLocale } = useTranslation()
  const location = useLocation()
  const navigate = useNavigate()

  const dueOrUpcomingCount = todaySchedule.filter(
    d => d.status === 'Due now' || d.status === 'Upcoming'
  ).length
  const missedCount = todaySchedule.filter(d => d.status === 'Missed').length
  const bellCount = isLive ? unreadCount : missedCount + (dueOrUpcomingCount > 0 ? 1 : 0)

  const handleCheckDue = async () => {
    setCheckingDue(true)
    try {
      const res = await generateDueNotifications()
      notify({
        title: 'Notifications refreshed',
        message: `${res?.generated_count || 0} new due notification(s). Doses are never auto-marked Taken.`,
        type: 'info',
      })
    } catch (err) {
      notify({ title: 'Check failed', message: err.message, type: 'error' })
    } finally {
      setCheckingDue(false)
    }
  }

  const handleLogout = async () => {
    try {
      await signOut()
      notify({ title: isDemo ? 'Exited Demo Preview' : 'Signed out safely', type: 'info' })
      navigate('/login')
    } catch (err) {
      notify({ title: 'Logout failed', message: err.message, type: 'error' })
    }
  }

  const renderSidebarContent = () => (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between px-4 py-5">
        <Link to="/" onClick={() => setDrawerOpen(false)}>
          <Logo subtitle />
        </Link>
        <button
          type="button"
          onClick={() => setDrawerOpen(false)}
          aria-label={t('common.closeMenu')}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 lg:hidden dark:hover:bg-slate-800"
        >
          <X size={20} />
        </button>
      </div>

      {isDemo && (
        <div className="px-4 pb-3">
          <div className="flex items-center justify-between rounded-xl bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900 ring-1 ring-amber-200 dark:bg-amber-950/50 dark:text-amber-200 dark:ring-amber-900">
            <span className="flex items-center gap-1.5">
              <FlaskConical size={13} />
              {t('common.demoMode')}
            </span>
            <Badge status="Demo">{t('status.Demo')}</Badge>
          </div>
        </div>
      )}

      <nav aria-label="Primary" className="thin-scroll flex-1 space-y-1 overflow-y-auto px-3 py-2">
        <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
          {t('nav.workspace')}
        </p>
        {NAV_ITEMS.map(({ to, labelKey, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            onClick={() => setDrawerOpen(false)}
            className={({ isActive }) =>
              `group flex items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition-all ${
                isActive
                  ? 'bg-teal-50 text-teal-800 shadow-[inset_3px_0_0_#0f766e] dark:bg-teal-950/60 dark:text-teal-200'
                  : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/70 dark:hover:text-white'
              }`
            }
          >
            <span className="flex items-center gap-3">
              <Icon size={18} className="shrink-0 opacity-90" />
              <span>{t(labelKey)}</span>
            </span>
            {to === '/reminders' && dueOrUpcomingCount > 0 && (
              <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[11px] font-bold tabular-nums text-sky-700 dark:bg-sky-950 dark:text-sky-300">
                {dueOrUpcomingCount}
              </span>
            )}
          </NavLink>
        ))}

        <p className="px-3 pt-5 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
          {t('nav.account')}
        </p>
        <NavLink
          to="/settings"
          onClick={() => setDrawerOpen(false)}
          className={({ isActive }) =>
            `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all ${
              isActive
                ? 'bg-teal-50 text-teal-800 shadow-[inset_3px_0_0_#0f766e] dark:bg-teal-950/60 dark:text-teal-200'
                : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/70 dark:hover:text-white'
            }`
          }
        >
          <Settings size={18} />
          <span>{t('nav.settings')}</span>
        </NavLink>
      </nav>

      <div className="border-t border-slate-200 p-3 dark:border-slate-800">
        <div className="flex items-center gap-3 rounded-xl bg-slate-50 p-2.5 dark:bg-slate-900/70">
          <Avatar name={profile?.fullName} src={profile?.avatarUrl} size="sm" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-slate-900 dark:text-white">
              {profile?.fullName || 'User'}
            </p>
            <p className="truncate text-[11px] text-slate-500 dark:text-slate-400">
              {profile?.email || ''}
            </p>
          </div>
          <button
            type="button"
            onClick={handleLogout}
            title={isDemo ? 'Exit Demo Preview' : 'Sign out'}
            aria-label={isDemo ? 'Exit Demo Preview' : 'Sign out'}
            className="rounded-lg p-1.5 text-slate-500 transition hover:bg-white hover:text-rose-600 dark:hover:bg-slate-800 dark:hover:text-rose-400"
          >
            <LogOut size={16} />
          </button>
        </div>
      </div>
    </div>
  )

  return (
    <div className="flex min-h-screen flex-col bg-[var(--surface-app)]">
      <DemoBanner />
      <div className="flex flex-1">
        <aside className="no-print hidden w-64 shrink-0 border-r border-slate-200 bg-white lg:sticky lg:top-0 lg:block lg:h-screen dark:border-slate-800 dark:bg-slate-950">
          {renderSidebarContent()}
        </aside>

        {drawerOpen && (
          <div className="fixed inset-0 z-50 lg:hidden" role="dialog" aria-modal="true">
            <div className="fixed inset-0 bg-slate-950/50 backdrop-blur-[2px]" onClick={() => setDrawerOpen(false)} />
            <aside className="relative z-10 h-full w-72 max-w-[85vw] border-r border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-950">
              {renderSidebarContent()}
            </aside>
          </div>
        )}

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="no-print sticky top-0 z-30 flex h-16 items-center justify-between gap-4 border-b border-slate-200 bg-white/90 px-4 backdrop-blur-md sm:px-6 lg:px-8 dark:border-slate-800 dark:bg-slate-950/85">
            <div className="flex items-center gap-3">
              <button
                type="button"
                aria-label={t('common.openMenu')}
                onClick={() => setDrawerOpen(true)}
                className="rounded-xl border border-slate-200 p-2 text-slate-600 hover:bg-slate-100 lg:hidden dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                <Menu size={18} />
              </button>
              <div className="hidden sm:block">
                <p className="text-sm font-semibold text-slate-900 dark:text-white">
                  {PAGE_TITLE_KEYS[location.pathname] ? t(PAGE_TITLE_KEYS[location.pathname]) : t('common.appName')}
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  {formatDateLocale(new Date(), {
                    weekday: 'short',
                    day: 'numeric',
                    month: 'short',
                    year: 'numeric',
                  })}
                </p>
              </div>
              <div className="sm:hidden">
                <Logo />
              </div>
            </div>

            <div className="relative flex items-center gap-2">
              <LanguageSwitcher compact />
              {!isDemo && (backendProfileStatus === 'unavailable' || Boolean(apiError)) && (
                <button
                  type="button"
                  onClick={refreshLiveData}
                  disabled={dataLoading}
                  title={t('common.syncIssue')}
                  className="hidden items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 ring-1 ring-amber-200 hover:bg-amber-100 disabled:opacity-60 md:inline-flex dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-900"
                >
                  <AlertCircle size={13} />
                  {dataLoading ? t('common.syncing') : t('common.syncIssue')}
                </button>
              )}

              {/* Notifications popover button */}
              <button
                type="button"
                aria-label={t('nav.toggleNotifications')}
                onClick={() => setNotifOpen(o => !o)}
                className="relative rounded-xl border border-slate-200 p-2 text-slate-600 transition hover:bg-slate-100 hover:text-teal-700 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                <BellRing size={18} />
                {bellCount > 0 && (
                  <span className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-500 px-1 text-[10px] font-bold text-white">
                    {isLive ? unreadCount : '!'}
                  </span>
                )}
              </button>

              {notifOpen && (
                <>
                  <div className="fixed inset-0 z-30" onClick={() => setNotifOpen(false)} />
                  <div className="absolute top-12 right-0 z-40 w-80 max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl dark:border-slate-700 dark:bg-slate-900">
                    <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
                      <div>
                        <p className="text-sm font-bold text-slate-900 dark:text-white">
                          {t('common.notifications')} {isLive && unreadCount > 0 ? `(${unreadCount})` : ''}
                        </p>
                        <p className="text-[11px] text-slate-500">{t('common.inAppOnlyNote')}</p>
                      </div>
                      {isLive && (
                        <Button size="sm" variant="ghost" loading={checkingDue} onClick={handleCheckDue} title={t('common.refresh')}>
                          <RefreshCw size={13} />
                        </Button>
                      )}
                    </div>
                    <div className="thin-scroll max-h-72 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
                      {isLive ? (
                        notifications.length === 0 ? (
                          <p className="px-4 py-6 text-center text-xs text-slate-500">
                            {t('common.noNotifications')}
                          </p>
                        ) : (
                          notifications.slice(0, 12).map(n => (
                            <div
                              key={n.id}
                              className={`flex items-start justify-between gap-2 px-4 py-3 text-xs ${
                                n.is_read ? 'opacity-65' : 'bg-teal-50/40 dark:bg-teal-950/20'
                              }`}
                            >
                              <div className="min-w-0">
                                <p className="font-semibold text-slate-900 dark:text-white">{n.title}</p>
                                <p className="mt-0.5 text-slate-600 dark:text-slate-300">{n.message}</p>
                                <p className="mt-1 text-[10px] text-slate-400">
                                  {new Date(n.scheduled_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })} · {formatTimestamp(n.scheduled_at)}
                                </p>
                              </div>
                              {!n.is_read && (
                                <button
                                  type="button"
                                  title={t('nav.markAsRead')}
                                  onClick={() => markNotificationRead(n.id)}
                                  className="shrink-0 rounded-md p-1 text-teal-700 hover:bg-teal-100 dark:text-teal-400 dark:hover:bg-teal-950"
                                >
                                  <CheckCheck size={14} />
                                </button>
                              )}
                            </div>
                          ))
                        )
                      ) : (
                        <div className="px-4 py-5 text-xs text-slate-600 dark:text-slate-300">
                          <p className="font-semibold text-slate-900 dark:text-white">{t('nav.demoReminderSummary')}</p>
                          <p className="mt-1">{dueOrUpcomingCount} · {missedCount}</p>
                          <Link
                            to="/reminders"
                            onClick={() => setNotifOpen(false)}
                            className="mt-2 inline-block font-semibold text-teal-700 underline dark:text-teal-400"
                          >
                            {t('nav.reminders')}
                          </Link>
                        </div>
                      )}
                    </div>
                  </div>
                </>
              )}

              <Link
                to="/settings"
                className="flex items-center gap-2.5 rounded-xl border border-slate-200 py-1 pr-3 pl-1 transition hover:border-teal-200 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
              >
                <Avatar name={profile?.fullName} src={profile?.avatarUrl} size="sm" />
                <span className="hidden text-sm font-medium text-slate-700 md:inline dark:text-slate-200">
                  {profile?.fullName?.split(' ')[0] || 'Account'}
                </span>
              </Link>
            </div>
          </header>

          {!isDemo && apiError && (
            <div className="no-print border-b border-amber-200 bg-amber-50/90 px-4 py-2.5 text-xs text-amber-950 sm:px-6 lg:px-8 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-100">
              <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2">
                  <AlertCircle size={14} className="shrink-0 text-amber-600" />
                  <span>{apiError}</span>
                </span>
                <Button size="sm" variant="secondary" loading={dataLoading} onClick={refreshLiveData}>
                  Retry
                </Button>
              </div>
            </div>
          )}

          <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 pb-24 sm:px-6 lg:px-8 lg:py-8 lg:pb-8 animate-fade-in">
            <Outlet />
          </main>

          {/* Mobile bottom navigation bar */}
          <nav
            aria-label="Mobile navigation"
            className="no-print fixed right-0 bottom-0 left-0 z-30 flex items-center justify-around border-t border-slate-200 bg-white/95 px-2 py-1.5 backdrop-blur-md lg:hidden dark:border-slate-800 dark:bg-slate-950/95"
          >
            {MOBILE_TABS.map(({ to, labelKey, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                className={({ isActive }) =>
                  `flex flex-col items-center gap-0.5 rounded-xl px-3 py-1 text-[10px] font-semibold transition ${
                    isActive
                      ? 'text-teal-700 dark:text-teal-300'
                      : 'text-slate-500 dark:text-slate-400'
                  }`
                }
              >
                <Icon size={19} />
                <span>{t(labelKey)}</span>
              </NavLink>
            ))}
          </nav>
        </div>
      </div>
    </div>
  )
}
