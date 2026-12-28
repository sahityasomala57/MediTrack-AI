import { useEffect, useRef, useState } from 'react'
import { Mic, MicOff } from 'lucide-react'
import { useTranslation } from '../../i18n/I18nContext'

export function VoiceMicButton({
  onTranscript,
  onFinalTranscript,
  onInterimTranscript,
  onError,
  lang,
  disabled = false,
  className = '',
}) {
  const { t, speechLang } = useTranslation()
  const [listening, setListening] = useState(false)
  const recRef = useRef(null)
  const activeSessionRef = useRef(false)
  const committedIndicesRef = useRef(new Set())
  const lastFinalChunkRef = useRef('')
  const SpeechRec = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null
  const supported = Boolean(SpeechRec)

  const cleanupRecognition = () => {
    const cur = recRef.current
    if (cur) {
      cur.onstart = null
      cur.onend = null
      cur.onerror = null
      cur.onresult = null
      try {
        cur.abort()
      } catch {
        // ignore abort error
      }
      recRef.current = null
    }
    activeSessionRef.current = false
    committedIndicesRef.current = new Set()
    onInterimTranscript?.('')
  }

  useEffect(() => {
    return () => {
      cleanupRecognition()
    }
  }, [])

  const toggle = () => {
    if (!supported) {
      onError?.(t('errors.voiceUnsupported'))
      return
    }
    if (listening || activeSessionRef.current) {
      const cur = recRef.current
      activeSessionRef.current = false
      onInterimTranscript?.('')
      try {
        cur?.stop()
      } catch {
        cleanupRecognition()
      }
      setListening(false)
      return
    }

    cleanupRecognition()
    try {
      const recognition = new SpeechRec()
      recognition.lang = lang || speechLang || 'en-IN'
      recognition.interimResults = true
      recognition.continuous = false
      recognition.maxAlternatives = 1

      activeSessionRef.current = true
      committedIndicesRef.current = new Set()
      lastFinalChunkRef.current = ''

      recognition.onstart = () => {
        if (recRef.current === recognition) {
          setListening(true)
        }
      }
      recognition.onend = () => {
        if (recRef.current === recognition) {
          activeSessionRef.current = false
          setListening(false)
          onInterimTranscript?.('')
          recRef.current = null
        }
      }
      recognition.onerror = evt => {
        if (recRef.current !== recognition) return
        activeSessionRef.current = false
        setListening(false)
        onInterimTranscript?.('')
        recRef.current = null
        if (evt.error === 'aborted' || evt.error === 'no-speech') return
        const msg =
          evt.error === 'not-allowed' || evt.error === 'service-not-allowed'
            ? t('errors.micDenied')
            : t('errors.voiceUnsupported')
        onError?.(msg)
      }
      recognition.onresult = evt => {
        if (recRef.current !== recognition || !activeSessionRef.current) return
        let interimCombined = ''
        for (let i = evt.resultIndex; i < evt.results.length; i += 1) {
          const result = evt.results[i]
          const transcript = (result?.[0]?.transcript || '').trim()
          if (!transcript) continue
          if (result.isFinal) {
            if (committedIndicesRef.current.has(i)) continue
            committedIndicesRef.current.add(i)
            if (transcript.toLowerCase() === lastFinalChunkRef.current.toLowerCase()) continue
            lastFinalChunkRef.current = transcript
            onInterimTranscript?.('')
            if (onFinalTranscript) {
              onFinalTranscript(transcript)
            } else {
              onTranscript?.(transcript)
            }
          } else {
            interimCombined = interimCombined ? `${interimCombined} ${transcript}` : transcript
          }
        }
        if (interimCombined) {
          onInterimTranscript?.(interimCombined)
        }
      }
      recRef.current = recognition
      recognition.start()
    } catch {
      cleanupRecognition()
      setListening(false)
      onError?.(t('errors.voiceUnsupported'))
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={disabled || !supported}
      title={
        !supported
          ? 'Voice search is not supported in this browser'
          : listening
          ? 'Stop listening'
          : 'Speak to search'
      }
      aria-label={listening ? 'Stop voice input' : 'Start voice input'}
      className={`inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition ${
        listening
          ? 'border-rose-300 bg-rose-50 text-rose-600 animate-pulse dark:border-rose-800 dark:bg-rose-950/60 dark:text-rose-300'
          : 'border-slate-200 bg-white text-slate-600 hover:border-teal-300 hover:text-teal-700 disabled:cursor-not-allowed disabled:opacity-45 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300'
      } ${className}`}
    >
      {listening ? <MicOff size={17} /> : <Mic size={17} />}
    </button>
  )
}
