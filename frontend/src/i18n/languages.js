export const SUPPORTED_LANGUAGES = [
  { code: 'en', name: 'English', nativeName: 'English', locale: 'en-IN', speech: 'en-IN' },
  { code: 'hi', name: 'Hindi', nativeName: 'हिन्दी', locale: 'hi-IN', speech: 'hi-IN' },
  { code: 'te', name: 'Telugu', nativeName: 'తెలుగు', locale: 'te-IN', speech: 'te-IN' },
  { code: 'ta', name: 'Tamil', nativeName: 'தமிழ்', locale: 'ta-IN', speech: 'ta-IN' },
  { code: 'kn', name: 'Kannada', nativeName: 'ಕನ್ನಡ', locale: 'kn-IN', speech: 'kn-IN' },
  { code: 'ml', name: 'Malayalam', nativeName: 'മലയാളം', locale: 'ml-IN', speech: 'ml-IN' },
  { code: 'mr', name: 'Marathi', nativeName: 'मराठी', locale: 'mr-IN', speech: 'mr-IN' },
  { code: 'bn', name: 'Bengali', nativeName: 'বাংলা', locale: 'bn-IN', speech: 'bn-IN' },
  { code: 'gu', name: 'Gujarati', nativeName: 'ગુજરાતી', locale: 'gu-IN', speech: 'gu-IN' },
]

export const LANGUAGE_MAP = Object.fromEntries(SUPPORTED_LANGUAGES.map(l => [l.code, l]))

export const LANGUAGE_STORAGE_KEY = 'meditrack_language_v1'

export function normalizeLangCode(code) {
  const clean = String(code || 'en').trim().toLowerCase()
  return LANGUAGE_MAP[clean] ? clean : 'en'
}
