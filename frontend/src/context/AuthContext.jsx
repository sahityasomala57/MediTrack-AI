import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { STORAGE_KEYS } from '../lib/constants'
import { configStatus, isSupabaseConfigured, supabase } from '../lib/supabase'
import { safeJsonParse } from '../lib/utils'
import { buildSampleProfile } from '../data/sample'
import { authService } from '../services/authService'
import { registerUnauthorizedHandler } from '../services/httpClient'

const AuthContext = createContext(null)

const DEFAULT_REMINDER_TIMES = {
  morning: '08:00',
  afternoon: '13:00',
  evening: '20:00',
  bedtime: '22:00',
}

const DEFAULT_PREFERENCES = {
  inAppReminders: true,
  soundAlert: true,
  emailSummary: false,
  timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Kolkata',
  reminderTimes: DEFAULT_REMINDER_TIMES,
}

function mapAuthError(error) {
  const msg = String(error?.message || '')
  const lower = msg.toLowerCase()
  if (lower.includes('invalid login credentials')) {
    return 'Incorrect email or password. Please check your details and try again.'
  }
  if (lower.includes('email not confirmed')) {
    return 'Your email address is not verified yet. Please check your inbox or resend the verification email.'
  }
  if (lower.includes('user already registered') || lower.includes('already been registered')) {
    return 'An account with this email already exists. Try signing in or resetting your password.'
  }
  if (lower.includes('rate limit') || lower.includes('too many requests')) {
    return 'Too many requests in a short time. Please wait a minute and try again.'
  }
  if (lower.includes('password should be at least')) {
    return 'Password does not meet the minimum length requirement.'
  }
  if (lower.includes('failed to fetch') || lower.includes('network')) {
    return 'Could not reach Supabase Auth. Check your internet connection and VITE_SUPABASE_URL.'
  }
  return msg || 'Authentication failed. Please try again.'
}

function loadPreferences() {
  return { ...DEFAULT_PREFERENCES, ...safeJsonParse(localStorage.getItem(STORAGE_KEYS.PREFERENCES), {}) }
}

function loadDemoProfile() {
  return { ...buildSampleProfile(), ...safeJsonParse(localStorage.getItem(STORAGE_KEYS.DEMO_PROFILE), {}) }
}

export function AuthProvider({ children }) {
  const [demoActive, setDemoActive] = useState(() => {
    if (configStatus.envDemoFlag) return true
    if (isSupabaseConfigured) return false
    return localStorage.getItem(STORAGE_KEYS.DEMO_ACTIVE) === 'true'
  })

  const [session, setSession] = useState(null)
  const [user, setUser] = useState(null)
  const [backendProfile, setBackendProfile] = useState(null)
  const [demoProfile, setDemoProfile] = useState(loadDemoProfile)
  const [preferences, setPreferences] = useState(loadPreferences)
  const [loading, setLoading] = useState(isSupabaseConfigured && !configStatus.envDemoFlag)
  const [authError, setAuthError] = useState('')
  const [isRecoverySession, setIsRecoverySession] = useState(false)
  const [backendProfileStatus, setBackendProfileStatus] = useState('idle') // idle | synced | unavailable
  const [backendProfileError, setBackendProfileError] = useState('')

  const authMode = demoActive ? 'demo' : isSupabaseConfigured ? 'live' : 'unconfigured'

  useEffect(() => {
    localStorage.setItem(STORAGE_KEYS.PREFERENCES, JSON.stringify(preferences))
  }, [preferences])

  useEffect(() => {
    if (authMode === 'demo') {
      localStorage.setItem(STORAGE_KEYS.DEMO_PROFILE, JSON.stringify(demoProfile))
    }
  }, [demoProfile, authMode])

  // Real Supabase Auth session lifecycle
  useEffect(() => {
    if (authMode !== 'live' || !supabase) {
      setLoading(false)
      return undefined
    }

    let mounted = true

    supabase.auth
      .getSession()
      .then(({ data, error }) => {
        if (!mounted) return
        if (error) setAuthError(mapAuthError(error))
        setSession(data?.session || null)
        setUser(data?.session?.user || null)
      })
      .catch(err => {
        if (mounted) setAuthError(mapAuthError(err))
      })
      .finally(() => {
        if (mounted) setLoading(false)
      })

    const { data: listener } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!mounted) return
      setSession(nextSession || null)
      setUser(nextSession?.user || null)
      setLoading(false)
      if (event === 'PASSWORD_RECOVERY') {
        setIsRecoverySession(true)
      }
      if (event === 'SIGNED_OUT') {
        setIsRecoverySession(false)
        setBackendProfile(null)
        setBackendProfileStatus('idle')
        setBackendProfileError('')
      }
    })

    return () => {
      mounted = false
      listener?.subscription?.unsubscribe()
    }
  }, [authMode])

  // Retrieve or auto-provision the authenticated user's MongoDB profile via GET /users/profile
  const refreshBackendProfile = useCallback(async () => {
    if (authMode !== 'live' || !session?.access_token || !configStatus.isApiConfigured) {
      return null
    }
    try {
      const data = await authService.getProfile()
      setBackendProfile(data)
      setBackendProfileStatus('synced')
      setBackendProfileError('')
      return data
    } catch (err) {
      setBackendProfileStatus('unavailable')
      setBackendProfileError(err.message || 'Unable to sync profile settings right now.')
      return null
    }
  }, [authMode, session?.access_token])

  useEffect(() => {
    if (authMode !== 'live' || !session?.access_token || !configStatus.isApiConfigured) {
      setBackendProfile(null)
      setBackendProfileStatus('idle')
      setBackendProfileError('')
      return undefined
    }
    refreshBackendProfile()
    return undefined
  }, [authMode, session?.access_token, refreshBackendProfile])

  // If Axios fails a 401 token refresh, sign out cleanly so stale sessions do not linger
  useEffect(() => {
    registerUnauthorizedHandler(err => {
      if (authMode === 'live' && supabase) {
        setAuthError(err?.message || 'Your session expired. Please sign in again.')
        supabase.auth.signOut().catch(() => {})
      }
    })
    return () => registerUnauthorizedHandler(null)
  }, [authMode])

  const enterDemoMode = useCallback(() => {
    localStorage.setItem(STORAGE_KEYS.DEMO_ACTIVE, 'true')
    setDemoActive(true)
    setAuthError('')
  }, [])

  const exitDemoMode = useCallback(() => {
    localStorage.removeItem(STORAGE_KEYS.DEMO_ACTIVE)
    setDemoActive(false)
    setAuthError('')
  }, [])

  const signUp = useCallback(async ({ name, email, password }) => {
    if (authMode !== 'live' || !supabase) {
      throw new Error('Supabase Auth is not configured. Add VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY first.')
    }
    setAuthError('')
    const { data, error } = await supabase.auth.signUp({
      email: email.trim(),
      password,
      options: {
        emailRedirectTo: `${window.location.origin}/auth/callback`,
        data: { full_name: name.trim() },
      },
    })
    if (error) {
      const msg = mapAuthError(error)
      setAuthError(msg)
      throw new Error(msg)
    }
    return {
      user: data.user,
      session: data.session,
      needsEmailConfirmation: !data.session,
    }
  }, [authMode])

  const signIn = useCallback(async ({ email, password }) => {
    if (authMode !== 'live' || !supabase) {
      throw new Error('Supabase Auth is not configured. Add VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY first.')
    }
    setAuthError('')
    const { data, error } = await supabase.auth.signInWithPassword({
      email: email.trim(),
      password,
    })
    if (error) {
      const msg = mapAuthError(error)
      setAuthError(msg)
      throw new Error(msg)
    }
    return data
  }, [authMode])

  const signOut = useCallback(async () => {
    setAuthError('')
    if (authMode === 'demo') {
      exitDemoMode()
      return
    }
    if (supabase) {
      const { error } = await supabase.auth.signOut()
      if (error) {
        const msg = mapAuthError(error)
        setAuthError(msg)
        throw new Error(msg)
      }
    }
    setSession(null)
    setUser(null)
    setBackendProfile(null)
    setIsRecoverySession(false)
    setBackendProfileStatus('idle')
    setBackendProfileError('')
  }, [authMode, exitDemoMode])

  const resendVerificationEmail = useCallback(async email => {
    if (authMode !== 'live' || !supabase) throw new Error('Supabase Auth is not configured.')
    const { error } = await supabase.auth.resend({
      type: 'signup',
      email: email.trim(),
      options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
    })
    if (error) throw new Error(mapAuthError(error))
  }, [authMode])

  const requestPasswordReset = useCallback(async email => {
    if (authMode !== 'live' || !supabase) throw new Error('Supabase Auth is not configured.')
    const { error } = await supabase.auth.resetPasswordForEmail(email.trim(), {
      redirectTo: `${window.location.origin}/reset-password`,
    })
    if (error) throw new Error(mapAuthError(error))
  }, [authMode])

  const updatePassword = useCallback(async newPassword => {
    if (authMode !== 'live' || !supabase) throw new Error('Supabase Auth is not configured.')
    const { error } = await supabase.auth.updateUser({ password: newPassword })
    if (error) throw new Error(mapAuthError(error))
    setIsRecoverySession(false)
  }, [authMode])

  // Real FastAPI PUT /users/profile (full_name, phone_number, preferred_timezone, reminder_times)
  const updateProfile = useCallback(async updates => {
    if (authMode === 'demo') {
      setDemoProfile(prev => ({ ...prev, ...updates }))
      if (updates.preferredTimezone || updates.reminderTimes) {
        setPreferences(prev => ({
          ...prev,
          ...(updates.preferredTimezone ? { timezone: updates.preferredTimezone } : {}),
          ...(updates.reminderTimes ? { reminderTimes: updates.reminderTimes } : {}),
        }))
      }
      return { savedTo: 'demo' }
    }
    if (authMode === 'live' && supabase) {
      if (!configStatus.isApiConfigured) {
        throw new Error('Backend service configuration is missing. Unable to save profile.')
      }

      const apiPayload = {}
      if (updates.fullName !== undefined) apiPayload.full_name = updates.fullName?.trim()
      if (updates.phone !== undefined) apiPayload.phone_number = updates.phone?.trim() || null
      if (updates.preferredTimezone !== undefined) {
        apiPayload.preferred_timezone = updates.preferredTimezone
      }
      if (updates.preferredLanguage !== undefined) {
        apiPayload.preferred_language = updates.preferredLanguage
      }
      if (updates.autoDecrementStock !== undefined) {
        apiPayload.auto_decrement_stock = Boolean(updates.autoDecrementStock)
      }
      if (updates.allergies !== undefined) {
        apiPayload.allergies = updates.allergies?.trim() || null
      }
      if (updates.healthConditions !== undefined) {
        apiPayload.health_conditions = updates.healthConditions?.trim() || null
      }
      if (updates.reminderTimes !== undefined) {
        apiPayload.reminder_times = updates.reminderTimes
      }

      // Persist authoritative profile record in MongoDB Atlas via FastAPI first
      const savedBackend = await authService.updateProfile(apiPayload)
      setBackendProfile(savedBackend)
      setBackendProfileStatus('synced')
      setBackendProfileError('')
      if (savedBackend?.preferred_timezone || savedBackend?.reminder_times) {
        setPreferences(prev => ({
          ...prev,
          timezone: savedBackend.preferred_timezone || prev.timezone,
          reminderTimes: { ...DEFAULT_REMINDER_TIMES, ...(savedBackend.reminder_times || {}) },
        }))
      }

      // Keep Supabase Auth display metadata aligned (non-blocking)
      if (updates.fullName !== undefined) {
        try {
          const { data } = await supabase.auth.updateUser({
            data: { full_name: savedBackend.full_name },
          })
          if (data?.user) setUser(data.user)
        } catch {
          // MongoDB profile is already updated; Supabase metadata sync is best-effort
        }
      }

      return { savedTo: 'backend', profile: savedBackend }
    }
    throw new Error('No active session to update.')
  }, [authMode])

  const updatePreferences = useCallback(async nextPrefs => {
    setPreferences(prev => ({ ...prev, ...nextPrefs }))
  }, [])

  const getAccessToken = useCallback(async () => {
    if (authMode !== 'live' || !supabase) return null
    const { data } = await supabase.auth.getSession()
    return data?.session?.access_token || null
  }, [authMode])

  const profile = useMemo(() => {
    if (authMode === 'demo') {
      return {
        ...demoProfile,
        preferredTimezone: demoProfile?.preferredTimezone || preferences.timezone || 'Asia/Kolkata',
        reminderTimes: {
          ...DEFAULT_REMINDER_TIMES,
          ...(preferences.reminderTimes || {}),
          ...(demoProfile?.reminderTimes || {}),
        },
      }
    }
    if (!user) return null
    const meta = user.user_metadata || {}
    return {
      id: backendProfile?.id || user.id,
      fullName: backendProfile?.full_name || meta.full_name || user.email?.split('@')[0] || 'User',
      email: backendProfile?.email || user.email || '',
      phone: backendProfile?.phone_number || '',
      preferredTimezone: backendProfile?.preferred_timezone || preferences.timezone || 'Asia/Kolkata',
      preferredLanguage: backendProfile?.preferred_language || 'en',
      autoDecrementStock: Boolean(backendProfile?.auto_decrement_stock),
      allergies: backendProfile?.allergies || '',
      healthConditions: backendProfile?.health_conditions || '',
      reminderTimes: {
        ...DEFAULT_REMINDER_TIMES,
        ...(backendProfile?.reminder_times || {}),
      },
      dateOfBirth: '', // Backend /users/profile stores full_name, phone_number, timezone, and slot times
      avatarUrl: '', // Backend has no avatar storage endpoint yet
      emailVerified: Boolean(user.email_confirmed_at),
      lastSignInAt: user.last_sign_in_at || null,
      createdAt: backendProfile?.created_at || user.created_at || null,
    }
  }, [authMode, demoProfile, preferences, user, backendProfile])

  const isAuthenticated = authMode === 'demo' || Boolean(session && user)

  const value = useMemo(
    () => ({
      authMode,
      isAuthenticated,
      isDemo: authMode === 'demo',
      isLive: authMode === 'live',
      isUnconfigured: authMode === 'unconfigured',
      loading,
      authError,
      setAuthError,
      user,
      session,
      backendProfile,
      profile,
      preferences,
      isRecoverySession,
      backendProfileStatus,
      backendProfileError,
      configStatus,
      enterDemoMode,
      exitDemoMode,
      signUp,
      signIn,
      signOut,
      resendVerificationEmail,
      requestPasswordReset,
      updatePassword,
      updateProfile,
      updatePreferences,
      refreshBackendProfile,
      getAccessToken,
    }),
    [
      authMode,
      isAuthenticated,
      loading,
      authError,
      user,
      session,
      backendProfile,
      profile,
      preferences,
      isRecoverySession,
      backendProfileStatus,
      backendProfileError,
      enterDemoMode,
      exitDemoMode,
      signUp,
      signIn,
      signOut,
      resendVerificationEmail,
      requestPasswordReset,
      updatePassword,
      updateProfile,
      updatePreferences,
      refreshBackendProfile,
      getAccessToken,
    ]
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
