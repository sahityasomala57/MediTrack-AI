import { AlertTriangle } from 'lucide-react'

export function Field({
  label,
  error,
  warning,
  helper,
  required = false,
  className = '',
  id,
  rightSlot,
  ...props
}) {
  const inputId = id || props.name
  const stateClass = error ? 'input-error' : warning ? 'input-warning' : ''
  return (
    <div className={className}>
      {label && (
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <label htmlFor={inputId} className="block text-sm font-medium text-slate-700 dark:text-slate-200">
            {label}
            {required && <span className="ml-0.5 text-rose-500">*</span>}
          </label>
          {warning && (
            <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
              <AlertTriangle size={11} />
              Verify
            </span>
          )}
        </div>
      )}
      <div className="relative">
        <input
          id={inputId}
          required={required}
          className={`input ${stateClass} ${rightSlot ? 'pr-10' : ''}`}
          aria-invalid={Boolean(error)}
          {...props}
        />
        {rightSlot && (
          <div className="absolute inset-y-0 right-0 flex items-center pr-2.5">
            {rightSlot}
          </div>
        )}
      </div>
      {error && <p className="mt-1 text-xs font-medium text-rose-600 dark:text-rose-400">{error}</p>}
      {!error && warning && <p className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-400">{warning}</p>}
      {!error && !warning && helper && <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{helper}</p>}
    </div>
  )
}

export function SelectField({
  label,
  options = [],
  error,
  warning,
  helper,
  required = false,
  className = '',
  id,
  ...props
}) {
  const selectId = id || props.name
  const stateClass = error ? 'input-error' : warning ? 'input-warning' : ''
  return (
    <div className={className}>
      {label && (
        <label htmlFor={selectId} className="mb-1.5 block text-sm font-medium text-slate-700 dark:text-slate-200">
          {label}
          {required && <span className="ml-0.5 text-rose-500">*</span>}
        </label>
      )}
      <select id={selectId} required={required} className={`input ${stateClass}`} {...props}>
        {options.map(opt =>
          typeof opt === 'string' ? (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ) : (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          )
        )}
      </select>
      {error && <p className="mt-1 text-xs font-medium text-rose-600 dark:text-rose-400">{error}</p>}
      {!error && warning && <p className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-400">{warning}</p>}
      {!error && !warning && helper && <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{helper}</p>}
    </div>
  )
}

export function TextareaField({ label, error, helper, required = false, className = '', id, ...props }) {
  const areaId = id || props.name
  return (
    <div className={className}>
      {label && (
        <label htmlFor={areaId} className="mb-1.5 block text-sm font-medium text-slate-700 dark:text-slate-200">
          {label}
          {required && <span className="ml-0.5 text-rose-500">*</span>}
        </label>
      )}
      <textarea
        id={areaId}
        required={required}
        className={`input min-h-[84px] resize-y ${error ? 'input-error' : ''}`}
        {...props}
      />
      {error && <p className="mt-1 text-xs font-medium text-rose-600 dark:text-rose-400">{error}</p>}
      {!error && helper && <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{helper}</p>}
    </div>
  )
}

export function ToggleSwitch({ checked, onChange, label, description, disabled = false }) {
  return (
    <label className={`flex items-start justify-between gap-4 ${disabled ? 'opacity-60' : 'cursor-pointer'}`}>
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-900 dark:text-white">{label}</p>
        {description && <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{description}</p>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        onClick={() => !disabled && onChange(!checked)}
        className={`relative mt-0.5 inline-flex h-6 w-11 shrink-0 rounded-full border-2 border-transparent transition-colors duration-200 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-600 ${
          checked ? 'bg-teal-600' : 'bg-slate-300 dark:bg-slate-700'
        }`}
      >
        <span
          className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition duration-200 ${
            checked ? 'translate-x-5' : 'translate-x-0'
          }`}
        />
      </button>
    </label>
  )
}
