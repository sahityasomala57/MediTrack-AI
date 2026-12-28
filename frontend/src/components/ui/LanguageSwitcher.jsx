import { Globe } from 'lucide-react'
import { useTranslation } from '../../i18n/I18nContext'

export function LanguageSwitcher({ compact = false, className = '' }) {
  const { lang, languages, setLanguage, t } = useTranslation()

  return (
    <label className={`inline-flex items-center gap-1.5 ${className}`}>
      <Globe size={15} className="shrink-0 text-teal-700 dark:text-teal-400" aria-hidden="true" />
      <span className="sr-only">{t('common.languageLabel')}</span>
      <select
        aria-label={t('common.languageLabel')}
        value={lang}
        onChange={e => setLanguage(e.target.value)}
        className={`rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700 outline-none transition hover:border-teal-300 focus:border-teal-500 focus:ring-2 focus:ring-teal-500/20 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 ${
          compact ? 'h-9 px-2' : 'h-10 px-3'
        }`}
      >
        {languages.map(item => (
          <option key={item.code} value={item.code}>
            {item.nativeName}{item.code !== 'en' ? ` (${item.name})` : ''}
          </option>
        ))}
      </select>
    </label>
  )
}
