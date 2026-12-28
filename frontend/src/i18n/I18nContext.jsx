import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { LANGUAGE_MAP, LANGUAGE_STORAGE_KEY, SUPPORTED_LANGUAGES, normalizeLangCode } from './languages'
import en from './locales/en'
import hi from './locales/hi'
import te from './locales/te'
import ta from './locales/ta'
import kn from './locales/kn'
import ml from './locales/ml'
import mr from './locales/mr'
import bn from './locales/bn'
import gu from './locales/gu'
import { useAuth } from '../context/AuthContext'

const CATALOGS = { en, hi, te, ta, kn, ml, mr, bn, gu }

const I18nContext = createContext(null)

function resolveKey(obj, path) {
  if (!obj || !path) return undefined
  return path.split('.').reduce((acc, part) => (acc && acc[part] !== undefined ? acc[part] : undefined), obj)
}

function interpolate(str, params) {
  if (!params || typeof str !== 'string') return str
  return str.replace(/\{(\w+)\}/g, (_, k) => (params[k] !== undefined && params[k] !== null ? String(params[k]) : `{${k}}`))
}

export function I18nProvider({ children }) {
  const { isLive, backendProfile, updateProfile } = useAuth()

  const [lang, setLangState] = useState(() => {
    try {
      return normalizeLangCode(localStorage.getItem(LANGUAGE_STORAGE_KEY))
    } catch {
      return 'en'
    }
  })

  // Sync from authenticated backend user profile when loaded
  useEffect(() => {
    if (isLive && backendProfile?.preferred_language) {
      const code = normalizeLangCode(backendProfile.preferred_language)
      setLangState(code)
      try {
        localStorage.setItem(LANGUAGE_STORAGE_KEY, code)
      } catch {
        // ignore storage restrictions
      }
    }
  }, [isLive, backendProfile?.preferred_language])

  // Keep <html lang="..."> updated for screen readers and browser font shaping
  useEffect(() => {
    const meta = LANGUAGE_MAP[lang] || LANGUAGE_MAP.en
    document.documentElement.lang = meta.code
  }, [lang])

  const setLanguage = useCallback(
    async (nextCode, { persist = true } = {}) => {
      const code = normalizeLangCode(nextCode)
      setLangState(code)
      try {
        localStorage.setItem(LANGUAGE_STORAGE_KEY, code)
      } catch {
        // ignore
      }
      if (persist && isLive) {
        try {
          await updateProfile({ preferredLanguage: code })
        } catch {
          // Local UI language still updates; caller can surface API error if explicit save
        }
      }
    },
    [isLive, updateProfile]
  )

  const currentMeta = LANGUAGE_MAP[lang] || LANGUAGE_MAP.en
  const catalog = CATALOGS[lang] || en

  const t = useCallback(
    (key, params) => {
      const localVal = resolveKey(catalog, key)
      if (typeof localVal === 'string') {
        return interpolate(localVal, params)
      }
      if (import.meta.env?.DEV) {
        console.warn(`[i18n] Missing translation key "${key}" for locale "${lang}".`)
      }
      const fallbackVal = resolveKey(en, key)
      if (typeof fallbackVal !== 'string') return key
      return interpolate(fallbackVal, params)
    },
    [catalog, lang]
  )

  const translateStatus = useCallback(
    rawStatus => {
      if (!rawStatus) return ''
      const val = resolveKey(catalog, `status.${rawStatus}`) ?? resolveKey(en, `status.${rawStatus}`)
      return typeof val === 'string' ? val : rawStatus
    },
    [catalog]
  )

  const translateError = useCallback(
    err => {
      if (!err) return t('errors.serverError')
      const code = err?.code
      const status = err?.status
      if (code === 'CANCELED') return t('errors.canceled')
      if (code === 'TIMEOUT') return t('errors.timeout')
      if (code === 'NETWORK_ERROR') return t('errors.network')
      if (code === 'API_UNCONFIGURED') return t('errors.apiUnconfigured')
      if (status === 401) return t('errors.unauthorized')
      if (status === 403) return t('errors.forbidden')
      if (status === 404) return t('errors.notFound')
      if (status === 409) return t('errors.conflict')
      if (status === 429) return t('errors.rateLimit')
      if (status >= 500) return t('errors.serverError')
      return err?.message || t('errors.serverError')
    },
    [t]
  )

  const formatDateLocale = useCallback(
    (dateInput, options = { day: 'numeric', month: 'short', year: 'numeric' }) => {
      if (!dateInput) return '—'
      try {
        const d = dateInput instanceof Date ? dateInput : new Date(dateInput)
        if (Number.isNaN(d.getTime())) return String(dateInput)
        return d.toLocaleDateString(currentMeta.locale, options)
      } catch {
        return String(dateInput)
      }
    },
    [currentMeta.locale]
  )

  const formatTimeLocale = useCallback(
    timeStr => {
      if (!timeStr) return '—'
      const [hStr, mStr] = String(timeStr).split(':')
      const h = Number(hStr)
      const m = Number(mStr)
      if (Number.isNaN(h) || Number.isNaN(m)) return String(timeStr)
      const d = new Date(2026, 0, 1, h, m, 0)
      try {
        return d.toLocaleTimeString(currentMeta.locale, { hour: 'numeric', minute: '2-digit' })
      } catch {
        return String(timeStr)
      }
    },
    [currentMeta.locale]
  )

  const formatNumberLocale = useCallback(
    value => {
      if (value === null || value === undefined || Number.isNaN(Number(value))) return '—'
      try {
        return new Intl.NumberFormat(currentMeta.locale).format(Number(value))
      } catch {
        return String(value)
      }
    },
    [currentMeta.locale]
  )

  const getGreeting = useCallback(() => {
    const hour = new Date().getHours()
    if (hour < 12) return t('common.greetingMorning')
    if (hour < 17) return t('common.greetingAfternoon')
    return t('common.greetingEvening')
  }, [t])

  const value = useMemo(
    () => ({
      lang,
      locale: currentMeta.locale,
      speechLang: currentMeta.speech,
      languages: SUPPORTED_LANGUAGES,
      currentLanguage: currentMeta,
      setLanguage,
      t,
      translateStatus,
      translateError,
      formatDateLocale,
      formatTimeLocale,
      formatNumberLocale,
      getGreeting,
    }),
    [
      lang,
      currentMeta,
      setLanguage,
      t,
      translateStatus,
      translateError,
      formatDateLocale,
      formatTimeLocale,
      formatNumberLocale,
      getGreeting,
    ]
  )

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useTranslation() {
  const ctx = useContext(I18nContext)
  if (!ctx) {
    throw new Error('useTranslation must be used within an I18nProvider')
  }
  return ctx
}
