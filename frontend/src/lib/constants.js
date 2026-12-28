export const APP_NAME = 'MediTrack AI'
export const APP_VERSION = '1.0.0-mvp'

// Separate storage keys ensure demo data never collides with live Supabase sessions
export const STORAGE_KEYS = {
  DEMO_ACTIVE: 'meditrack_demo_session_active_v1',
  DEMO_STATE: 'meditrack_demo_state_v1',
  DEMO_PROFILE: 'meditrack_demo_profile_v1',
  PREFERENCES: 'meditrack_user_prefs_v1',
  THEME: 'meditrack_theme_v1',
}

export const MEDICINE_FORMS = [
  'Tablet',
  'Capsule',
  'Syrup',
  'Drops',
  'Inhaler',
  'Injection',
  'Ointment',
  'Other',
]

export const FREQUENCY_PRESETS = [
  { label: 'Once daily', value: 'Once daily', defaultTimes: ['09:00'] },
  { label: 'Once daily (Morning)', value: 'Once daily (Morning)', defaultTimes: ['08:00'] },
  { label: 'Once daily (Night)', value: 'Once daily (Night)', defaultTimes: ['21:00'] },
  { label: 'Twice daily', value: 'Twice daily', defaultTimes: ['08:00', '20:00'] },
  { label: 'Three times daily', value: 'Three times daily', defaultTimes: ['08:00', '14:00', '20:00'] },
  { label: 'Four times daily', value: 'Four times daily', defaultTimes: ['07:00', '12:00', '17:00', '22:00'] },
  { label: 'Every 8 hours', value: 'Every 8 hours', defaultTimes: ['06:00', '14:00', '22:00'] },
  { label: 'Custom', value: 'Custom', defaultTimes: ['09:00'] },
]

export const COMMON_INSTRUCTIONS = [
  'After food',
  'Before food',
  'With food',
  'Empty stomach',
  'Before bedtime',
  'With a full glass of water',
]

export const TIMEZONES = [
  'Asia/Kolkata',
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Los_Angeles',
  'Europe/London',
  'Europe/Berlin',
  'Asia/Dubai',
  'Asia/Singapore',
  'Australia/Sydney',
]

export const ALLOWED_PRESCRIPTION_TYPES = [
  'application/pdf',
  'image/jpeg',
  'image/png',
]

export const ALLOWED_PRESCRIPTION_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png']
export const MAX_PRESCRIPTION_SIZE_BYTES = 10 * 1024 * 1024 // 10 MB

export const MEDICAL_SAFETY_NOTICE =
  'MediTrack AI provides general medication information based on your saved records only. It cannot prescribe medication, change dosages, diagnose conditions, or advise stopping treatment. Always consult a licensed doctor or pharmacist.'
