import { createClient } from '@supabase/supabase-js'
import { isValidHttpUrl } from './utils'

const rawUrl = (import.meta.env.VITE_SUPABASE_URL || '').trim()
const rawPublishableKey = (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY || '').trim()
const rawAnonKey = (import.meta.env.VITE_SUPABASE_ANON_KEY || '').trim()
const rawKey = rawPublishableKey || rawAnonKey
const rawApiBaseUrl = (import.meta.env.VITE_API_BASE_URL || '').trim().replace(/\/$/, '')
const envDemoFlag = String(import.meta.env.VITE_DEMO_MODE || '').toLowerCase() === 'true'

function isPlaceholder(val) {
  if (!val) return true
  const lower = val.toLowerCase()
  return (
    lower.includes('your-project-id') ||
    lower.includes('your-publishable') ||
    lower.includes('your-anon-key') ||
    lower.includes('placeholder')
  )
}

const urlValid = isValidHttpUrl(rawUrl) && !isPlaceholder(rawUrl)
const keyValid = Boolean(rawKey) && !isPlaceholder(rawKey)

export const missingSupabaseVars = [
  ...(!urlValid ? ['VITE_SUPABASE_URL'] : []),
  ...(!keyValid ? ['VITE_SUPABASE_PUBLISHABLE_KEY (or VITE_SUPABASE_ANON_KEY)'] : []),
]

export const isSupabaseConfigured = urlValid && keyValid

// Safety check: warn in dev console if someone accidentally pastes a service_role/secret key
if (
  import.meta.env.DEV &&
  rawKey &&
  (rawKey.startsWith('sb_secret_') || rawKey.toLowerCase().includes('service_role'))
) {
  console.error(
    '[MediTrack AI] SECURITY WARNING: Never use a Supabase service_role or secret key in the frontend! Use the publishable/anon key only.'
  )
}

export const supabase = isSupabaseConfigured
  ? createClient(rawUrl, rawKey, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
        flowType: 'pkce',
      },
    })
  : null

export const configStatus = {
  isSupabaseConfigured,
  missingSupabaseVars,
  hasValidUrl: urlValid,
  hasValidKey: keyValid,
  keyTypeLabel: rawPublishableKey
    ? 'Publishable key'
    : rawAnonKey
      ? 'Anon key (legacy)'
      : 'Not configured',
  supabaseHost: urlValid ? new URL(rawUrl).host : null,
  apiBaseUrl: rawApiBaseUrl || '',
  isApiConfigured: isValidHttpUrl(rawApiBaseUrl),
  envDemoFlag,
}
