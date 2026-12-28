import { useEffect, useRef, useState } from 'react'
import {
  Send,
  Bot,
  Trash2,
  AlertCircle,
  BookOpen,
  RotateCcw,
  Sparkles,
  Copy,
  Check,
  ExternalLink,
  MessageSquarePlus,
  History,
  ThumbsUp,
  ThumbsDown,
  Database,
  ShieldCheck,
  AlertTriangle,
  UserCheck,
} from 'lucide-react'
import {
  AlertBanner,
  Badge,
  Button,
  Card,
  ConfirmDialog,
  Modal,
  PageHeader,
} from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useAppData } from '../context/AppDataContext'
import { useToast } from '../context/ToastContext'
import { useTranslation } from '../i18n/I18nContext'
import { assistantService } from '../services/api'
import { VoiceMicButton } from '../components/ui/VoiceMicButton'
import { formatTimestamp } from '../lib/utils'

const ASSISTANT_LANGUAGES = [
  { code: 'en', label: 'English', speech: 'en-IN' },
  { code: 'hi', label: 'Hindi (हिन्दी)', speech: 'hi-IN' },
  { code: 'te', label: 'Telugu (తెలుగు)', speech: 'te-IN' },
  { code: 'ta', label: 'Tamil (தமிழ்)', speech: 'ta-IN' },
  { code: 'kn', label: 'Kannada (ಕನ್ನಡ)', speech: 'kn-IN' },
  { code: 'ml', label: 'Malayalam (മലയാളം)', speech: 'ml-IN' },
  { code: 'mr', label: 'Marathi (मराठी)', speech: 'mr-IN' },
  { code: 'bn', label: 'Bengali (বাংলা)', speech: 'bn-IN' },
  { code: 'gu', label: 'Gujarati (ગુજરાતી)', speech: 'gu-IN' },
]

const SUGGESTED_QUESTIONS = [
  'What does "after food" or "once daily" mean?',
  'What is general guidance for storing medicines safely?',
  'Can I change my dosage or stop a medicine?',
]

function buildDemoReply(question, activeMedicines, todaySchedule) {
  const q = question.toLowerCase()
  if (q.includes('stop') || q.includes('change dose') || q.includes('change my dosage') || q.includes('prescribe')) {
    return {
      content:
        'I cannot prescribe medication, change dosages, or advise stopping treatment. Always consult a licensed doctor or pharmacist.',
      sources: [],
      insufficient_evidence: false,
    }
  }
  if (q.includes('schedule') || q.includes('upcoming')) {
    const upcoming = todaySchedule.filter(d => d.status === 'Upcoming' || d.status === 'Due now')
    return {
      content: upcoming.length
        ? `Upcoming today (Demo):\n${upcoming.map(d => `• ${d.time} — ${d.name} ${d.dosage}`).join('\n')}`
        : 'No upcoming doses remaining today in Demo Preview.',
      sources: [],
      insufficient_evidence: false,
    }
  }
  const med = activeMedicines.find(m => q.includes(m.name.toLowerCase()))
  if (med) {
    return {
      content: `Demo record for ${med.name}: ${med.dosage}, ${med.frequency}, ${med.instructions || 'no extra instructions'}.`,
      sources: [],
      insufficient_evidence: false,
    }
  }
  return {
    content:
      'Demo Preview replies are limited to sample medication data. Sign in to use your saved medicines and curated medical reference guides.',
    sources: [],
    insufficient_evidence: true,
  }
}

export default function Assistant() {
  const { isDemo, isLive } = useAuth()
  const {
    activeMedicines,
    todaySchedule,
    conversations,
    setLiveConversations,
    chatMessages,
    appendDemoChatMessage,
    clearDemoChatMessages,
  } = useAppData()
  const { notify } = useToast()
  const { t, lang, setLanguage, languages, speechLang } = useTranslation()

  const suggestedQuestions = [
    t('assistant.suggested1'),
    t('assistant.suggested2'),
    t('assistant.suggested3'),
  ]

  // Live conversation state
  const [activeConvId, setActiveConvId] = useState(null)
  const [liveMessages, setLiveMessages] = useState([])
  const [loadingConv, setLoadingConv] = useState(false)
  const [deletingConvId, setDeletingConvId] = useState(null)
  const [feedbackSentFor, setFeedbackSentFor] = useState(null)

  const [input, setInput] = useState('')
  const [interimTranscript, setInterimTranscript] = useState('')
  const [sending, setSending] = useState(false)
  const [errorState, setErrorState] = useState(null)
  const [copiedKey, setCopiedKey] = useState(null)
  const [confirmClearDemo, setConfirmClearDemo] = useState(false)
  const [kbDocs, setKbDocs] = useState([])
  const [kbModalOpen, setKbModalOpen] = useState(false)
  const kbDocCount = isLive ? kbDocs.length : null
  const bottomRef = useRef(null)
  const abortControllerRef = useRef(null)
  const sendingRef = useRef(false)

  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    if (!isLive) {
      setKbDocs([])
      return undefined
    }
    const controller = new AbortController()
    let active = true
    assistantService
      .listKnowledgeDocuments({ signal: controller.signal })
      .then(docs => {
        if (active) setKbDocs(Array.isArray(docs) ? docs : [])
      })
      .catch(() => {
        if (active) setKbDocs([])
      })
    return () => {
      active = false
      controller.abort()
    }
  }, [isLive])

  const displayedMessages = isLive
    ? liveMessages
    : chatMessages.map(m => ({
        role: m.role,
        content: m.text,
        sources: m.sources || [],
        personal_records: m.personal_records || [],
        insufficient_evidence: Boolean(m.insufficient_evidence),
        created_at: m.timestamp,
      }))

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [displayedMessages.length, sending])

  const loadConversationsList = async () => {
    if (!isLive) return
    try {
      const list = await assistantService.listConversations()
      setLiveConversations(Array.isArray(list) ? list : [])
    } catch {
      // handled cleanly elsewhere
    }
  }

  const openConversation = async convId => {
    setLoadingConv(true)
    setErrorState(null)
    try {
      const detail = await assistantService.getConversation(convId)
      setActiveConvId(detail.id)
      setLiveMessages(detail.messages || [])
      setFeedbackSentFor(null)
    } catch (err) {
      notify({ title: 'Could not load conversation', message: err.message, type: 'error' })
    } finally {
      setLoadingConv(false)
    }
  }

  const startNewChat = () => {
    abortControllerRef.current?.abort()
    sendingRef.current = false
    setSending(false)
    setActiveConvId(null)
    setLiveMessages([])
    setErrorState(null)
    setFeedbackSentFor(null)
  }

  const cancelPendingRequest = () => {
    abortControllerRef.current?.abort()
  }

  const sendMessage = async (rawText, { isRetry = false } = {}) => {
    const question = rawText.trim()
    if (question.length < 3 || sendingRef.current) return
    sendingRef.current = true
    if (!isRetry) setInput('')
    setErrorState(null)

    if (isLive) {
      const controller = new AbortController()
      abortControllerRef.current = controller
      if (!isRetry) {
        const nowIso = new Date().toISOString()
        setLiveMessages(prev => [...prev, { role: 'user', content: question, sources: [], created_at: nowIso }])
      }
      setSending(true)
      try {
        const res = await assistantService.sendMessage({
          question,
          conversationId: activeConvId,
          language: lang,
          signal: controller.signal,
        })
        setActiveConvId(res.conversation_id)
        setLiveMessages(prev => [
          ...prev,
          {
            role: 'assistant',
            content: res.answer,
            sources: res.sources || [],
            personal_records: res.personal_records || [],
            insufficient_evidence: Boolean(res.insufficient_evidence),
            provider: res.provider,
            model: res.model,
            fallback_used: Boolean(res.fallback_used),
            created_at: new Date().toISOString(),
          },
        ])
        await loadConversationsList()
      } catch (err) {
        if (!err?.isCanceled) {
          setErrorState({
            message: err.message || 'Unable to generate a response right now. Please retry.',
            lastQuestion: question,
          })
        }
      } finally {
        abortControllerRef.current = null
        sendingRef.current = false
        setSending(false)
      }
      return
    }

    appendDemoChatMessage({ role: 'user', text: question })
    setSending(true)
    setTimeout(() => {
      const reply = buildDemoReply(question, activeMedicines, todaySchedule)
      appendDemoChatMessage({
        role: 'assistant',
        text: reply.content,
        sources: reply.sources,
        insufficient_evidence: reply.insufficient_evidence,
      })
      sendingRef.current = false
      setSending(false)
    }, 400)
  }

  const handleFeedback = async helpful => {
    if (!isLive || !activeConvId) return
    try {
      await assistantService.submitFeedback({
        conversationId: activeConvId,
        rating: helpful ? 5 : 2,
        helpful,
      })
      setFeedbackSentFor(activeConvId)
      notify({ title: 'Feedback saved', type: 'success' })
    } catch (err) {
      notify({ title: 'Feedback failed', message: err.message, type: 'error' })
    }
  }

  const copyMessage = async (key, text) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopiedKey(key)
      setTimeout(() => setCopiedKey(null), 1600)
    } catch {
      // ignore
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t('assistant.title')}
        subtitle={t('assistant.subtitle')}
        badge={isDemo ? <Badge status="Demo" dot>{t('status.Demo')}</Badge> : null}
        actions={
          isLive ? (
            <Button variant="secondary" size="sm" onClick={startNewChat}>
              <MessageSquarePlus size={14} />
              {t('assistant.newChat')}
            </Button>
          ) : (
            <Button variant="secondary" size="sm" onClick={() => setConfirmClearDemo(true)}>
              <Trash2 size={14} />
              {t('assistant.clearDemo')}
            </Button>
          )
        }
      />

      <AlertBanner variant="safety" title={t('assistant.title')}>
        {t('common.medicalSafetyBanner')}
      </AlertBanner>

      <div className="grid gap-6 xl:grid-cols-[1fr_320px]">
        {/* Chat Pane */}
        <Card className="flex h-[640px] flex-col overflow-hidden p-0">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-teal-600 to-emerald-600 text-white">
                <Bot size={18} />
              </div>
              <div>
                <p className="text-sm font-bold text-slate-900 dark:text-white">{t('assistant.cardTitle')}</p>
                <p className="text-[11px] text-slate-500">
                  {isLive ? t('assistant.cardSubLive') : t('assistant.cardSubDemo')}
                </p>
              </div>
            </div>
              <div className="flex items-center gap-2">
                <select
                  aria-label={t('common.languageLabel')}
                  value={lang}
                  onChange={e => setLanguage(e.target.value)}
                  className="h-8 rounded-lg border border-slate-200 bg-white px-2 text-xs font-medium text-slate-700 outline-none focus:border-teal-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
                >
                  {languages.map(l => (
                    <option key={l.code} value={l.code}>{l.nativeName}</option>
                  ))}
                </select>
                <Sparkles size={16} className="text-teal-600 dark:text-teal-400" />
              </div>
          </div>

          <div className="thin-scroll flex-1 space-y-4 overflow-y-auto px-5 py-5" aria-live="polite">
            {loadingConv ? (
              <p className="py-10 text-center text-sm text-slate-500">{t('common.loading')}</p>
            ) : displayedMessages.length === 0 ? (
              <div className="flex h-full flex-col items-center justify-center px-6 text-center">
                <Bot size={34} className="mb-3 text-teal-600 opacity-80" />
                <p className="font-display text-base font-bold text-slate-900 dark:text-white">
                  {t('assistant.emptyTitle')}
                </p>
                <p className="mt-1 max-w-sm text-xs leading-relaxed text-slate-500">
                  {t('assistant.emptyDesc')}
                </p>
              </div>
            ) : (
              displayedMessages.map((msg, idx) => {
                const isUser = msg.role === 'user'
                const msgKey = `${idx}_${msg.created_at}`
                return (
                  <div key={msgKey} className={`flex flex-col ${isUser ? 'items-end' : 'items-start'}`}>
                    <div
                      className={`max-w-[88%] rounded-2xl px-4 py-3 text-sm leading-relaxed sm:max-w-[78%] ${
                        isUser
                          ? 'rounded-br-md bg-teal-700 text-white'
                          : 'rounded-bl-md border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-100'
                      }`}
                    >
                      {!isUser && msg.model && (
                        <p className="mb-1.5 text-[10px] font-medium text-slate-400">
                          {msg.provider ? `${msg.provider} · ` : ''}{msg.model}
                        </p>
                      )}
                      <p className="whitespace-pre-line">{msg.content}</p>

                      {!isUser && msg.sources?.length > 0 && (
                        <details className="mt-3 border-t border-slate-200 pt-2.5 dark:border-slate-700">
                          <summary className="flex cursor-pointer list-none items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-teal-700 hover:underline dark:text-teal-300">
                            <BookOpen size={11} />
                            {t('assistant.sourcesTitle')} ({msg.sources.length})
                          </summary>
                          <div className="mt-2 space-y-1.5">
                            {msg.sources.map((src, sIdx) => (
                              <div
                                key={`${src.chunk_id || sIdx}`}
                                className="rounded-xl bg-white p-2.5 text-xs ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-700"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <strong className="text-slate-900 dark:text-white">
                                    {src.title}
                                    {src.page_number ? (
                                      <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                                        p. {src.page_number}
                                      </span>
                                    ) : null}
                                  </strong>
                                  {typeof src.similarity_score === 'number' && (
                                    <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[10px] font-semibold tabular-nums text-teal-700 dark:bg-teal-950 dark:text-teal-300">
                                      {Math.round(src.similarity_score * 100)}% match
                                    </span>
                                  )}
                                </div>
                                {src.source_organization && (
                                  <p className="mt-0.5 text-[11px] text-slate-500">{src.source_organization}</p>
                                )}
                                {src.excerpt && (
                                  <p className="mt-1 text-[11px] leading-relaxed text-slate-600 dark:text-slate-300">{src.excerpt}</p>
                                )}
                                {src.source_url && (
                                  <a
                                    href={src.source_url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-semibold text-teal-700 hover:underline dark:text-teal-400"
                                  >
                                    Open source <ExternalLink size={10} />
                                  </a>
                                )}
                              </div>
                            ))}
                          </div>
                        </details>
                      )}

                      {!isUser && msg.personal_records?.length > 0 && (
                        <div className="mt-3 space-y-2 border-t border-slate-200 pt-2.5 dark:border-slate-700">
                          <p className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-indigo-700 dark:text-indigo-300">
                            <UserCheck size={12} />
                            From Your Saved Records ({msg.personal_records.length})
                          </p>
                          <div className="space-y-1.5">
                            {msg.personal_records.map((rec, rIdx) => {
                              const isVerified = rec.record_type === 'verified_prescription' || rec.record_type === 'medicine_confirmed'
                              const isUnverifiedOcr = rec.record_type === 'unverified_prescription'
                              return (
                                <div
                                  key={`${rec.record_id || rIdx}`}
                                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white p-2.5 text-xs ring-1 ring-slate-200 dark:bg-slate-900 dark:ring-slate-700"
                                >
                                  <div className="flex items-center gap-1.5">
                                    {isVerified ? (
                                      <ShieldCheck size={13} className="shrink-0 text-teal-600" />
                                    ) : (
                                      <AlertTriangle size={13} className="shrink-0 text-amber-600" />
                                    )}
                                    <strong className="text-slate-900 dark:text-white">{rec.label}</strong>
                                    {rec.detail && <span className="text-[11px] text-slate-500">· {rec.detail}</span>}
                                  </div>
                                  <Badge status={isUnverifiedOcr ? 'needs_review' : isVerified ? 'confirmed' : 'user_entered'}>
                                    {isUnverifiedOcr
                                      ? 'Unverified OCR'
                                      : rec.record_type === 'verified_prescription'
                                        ? 'Confirmed Rx'
                                        : rec.record_type === 'medicine_confirmed'
                                          ? 'Confirmed Medicine'
                                          : 'User Entered'}
                                  </Badge>
                                </div>
                              )
                            })}
                          </div>
                        </div>
                      )}
                    </div>
                    <div className="mt-1 flex items-center gap-2 px-1 text-[11px] text-slate-400">
                      <span>{formatTimestamp(msg.created_at)}</span>
                      {!isUser && (
                        <button
                          type="button"
                          onClick={() => copyMessage(msgKey, msg.content)}
                          className="inline-flex items-center gap-1 hover:text-teal-700"
                        >
                          {copiedKey === msgKey ? <Check size={11} /> : <Copy size={11} />}
                          {copiedKey === msgKey ? 'Copied' : 'Copy'}
                        </button>
                      )}
                    </div>
                  </div>
                )
              })
            )}

            {sending && (
              <div className="flex items-center justify-between gap-2.5 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-2.5 dark:border-slate-700 dark:bg-slate-800/70">
                <div className="flex items-center gap-2.5">
                  <div className="flex items-center gap-1.5">
                    <span className="typing-dot h-2 w-2 rounded-full bg-teal-600" />
                    <span className="typing-dot h-2 w-2 rounded-full bg-teal-600" />
                    <span className="typing-dot h-2 w-2 rounded-full bg-teal-600" />
                  </div>
                  <span className="text-xs text-slate-600 dark:text-slate-300">{t('assistant.reviewingGuidance')}</span>
                </div>
                {isLive && (
                  <button
                    type="button"
                    onClick={cancelPendingRequest}
                    className="rounded-lg px-2 py-1 text-xs font-medium text-slate-500 transition hover:bg-slate-200/70 hover:text-slate-800 dark:hover:bg-slate-700 dark:hover:text-slate-200"
                  >
                    {t('common.cancel')}
                  </button>
                )}
              </div>
            )}

            {errorState && (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 p-3.5 text-xs text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-100">
                <span className="flex items-start gap-2">
                  <AlertCircle size={15} className="mt-0.5 shrink-0 text-rose-600" />
                  {errorState.message}
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={sending}
                  onClick={() => sendMessage(errorState.lastQuestion, { isRetry: true })}
                >
                  <RotateCcw size={13} /> Retry
                </Button>
              </div>
            )}

            <div ref={bottomRef} />
          </div>

          {/* Feedback bar for live saved conversations */}
          {isLive && activeConvId && displayedMessages.length > 0 && feedbackSentFor !== activeConvId && (
            <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/50 px-5 py-2 text-xs text-slate-500 dark:border-slate-800 dark:bg-slate-900/40">
              <span>{t('assistant.helpfulPrompt')}</span>
              <div className="flex gap-2">
                <button type="button" onClick={() => handleFeedback(true)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-emerald-50 hover:text-emerald-700">
                  <ThumbsUp size={13} /> {t('common.yes')}
                </button>
                <button type="button" onClick={() => handleFeedback(false)} className="inline-flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-rose-50 hover:text-rose-700">
                  <ThumbsDown size={13} /> {t('common.no')}
                </button>
              </div>
            </div>
          )}

          {/* Suggestions + Composer */}
          <div className="space-y-3 border-t border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-900/50">
            <div className="flex flex-wrap gap-1.5">
              {suggestedQuestions.map(prompt => (
                <button
                  key={prompt}
                  type="button"
                  disabled={sending}
                  onClick={() => sendMessage(prompt)}
                  className="rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-teal-300 hover:bg-teal-50 hover:text-teal-800 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                >
                  {prompt}
                </button>
              ))}
            </div>
            {interimTranscript && (
              <p className="mb-2 rounded-lg bg-teal-50 px-3 py-1.5 text-xs text-teal-800 dark:bg-teal-950/50 dark:text-teal-200">
                <span className="font-semibold">...</span> {interimTranscript}
              </p>
            )}
            <form
              className="flex gap-2.5"
              onSubmit={e => {
                e.preventDefault()
                setInterimTranscript('')
                sendMessage(input)
              }}
            >
              <input
                type="text"
                value={input}
                onChange={e => setInput(e.target.value)}
                placeholder={t('assistant.placeholder')}
                aria-label={t('assistant.title')}
                className="input flex-1"
              />
              <VoiceMicButton
                lang={speechLang}
                disabled={sending}
                onInterimTranscript={setInterimTranscript}
                onFinalTranscript={text =>
                  setInput(prev => {
                    const cleanPrev = prev.trim()
                    if (!cleanPrev) return text
                    if (cleanPrev.toLowerCase().endsWith(text.toLowerCase())) return prev
                    return `${cleanPrev} ${text}`
                  })
                }
                onError={msg => notify({ title: t('assistant.title'), message: msg, type: 'warning' })}
              />
              <Button type="submit" disabled={input.trim().length < 3 || sending}>
                <Send size={15} />
                <span className="hidden sm:inline">{t('assistant.sendBtn')}</span>
              </Button>
            </form>
          </div>
        </Card>

        {/* Right Sidebar: Conversation History (Live) + RAG Info */}
        <div className="space-y-4">
          {isLive && (
            <Card className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-1.5 font-display text-sm font-bold text-slate-900 dark:text-white">
                  <History size={15} className="text-teal-600" />
                  {t('assistant.savedConversations', { count: conversations.length })}
                </h2>
              </div>
              {conversations.length === 0 ? (
                <p className="text-xs text-slate-500">{t('assistant.noConversations')}</p>
              ) : (
                <ul className="thin-scroll max-h-72 space-y-1.5 overflow-y-auto">
                  {conversations.map(conv => (
                    <li
                      key={conv.id}
                      className={`flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs transition ${
                        activeConvId === conv.id
                          ? 'border-teal-300 bg-teal-50/70 dark:border-teal-700 dark:bg-teal-950/40'
                          : 'border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/60'
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => openConversation(conv.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <p className="truncate font-semibold text-slate-900 dark:text-white">{conv.title}</p>
                        <p className="text-[10px] text-slate-500">{conv.message_count} messages</p>
                      </button>
                      <button
                        type="button"
                        aria-label={t('assistant.deleteConversation')}
                        onClick={() => setDeletingConvId(conv.id)}
                        className="shrink-0 rounded-md p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      >
                        <Trash2 size={13} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          <Card className="space-y-2.5 text-xs text-slate-600 dark:text-slate-300">
            <h2 className="flex items-center gap-1.5 font-display text-sm font-bold text-slate-900 dark:text-white">
              <Database size={14} className="text-teal-600" />
              {t('assistant.libraryTitle')}
            </h2>
            {isLive && kbDocCount !== null && (
              <button
                type="button"
                onClick={() => setKbModalOpen(true)}
                className="flex w-full items-center justify-between rounded-xl bg-slate-50 px-3 py-2 transition hover:bg-slate-100 dark:bg-slate-800/60 dark:hover:bg-slate-800"
              >
                <span>{t('assistant.libraryGuides')}</span>
                <Badge status={kbDocCount > 0 ? 'Verified' : 'needs_review'}>{kbDocCount}</Badge>
              </button>
            )}
            <p className="leading-relaxed">
              {t('assistant.libraryDesc')}
            </p>
          </Card>
        </div>
      </div>

      <Modal
        open={kbModalOpen}
        onClose={() => setKbModalOpen(false)}
        title={t('assistant.libraryTitle')}
        subtitle={t('assistant.libraryDesc')}
      >
        {kbDocs.length === 0 ? (
          <p className="text-sm text-slate-500">
            No public medical reference guides are currently loaded in the library.
          </p>
        ) : (
          <ul className="space-y-2.5 text-sm">
            {kbDocs.map(doc => (
              <li key={doc.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <strong className="text-slate-900 dark:text-white">{doc.title}</strong>
                  <Badge status="Verified">{doc.chunk_count} section{doc.chunk_count === 1 ? '' : 's'}</Badge>
                </div>
                <p className="mt-0.5 text-xs text-slate-500">
                  {doc.source_organization}
                  {doc.publication_date ? ` · ${doc.publication_date}` : ''}
                </p>
                {doc.source_url && (
                  <a
                    href={doc.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="mt-1 inline-flex items-center gap-1 text-xs font-semibold text-teal-700 hover:underline dark:text-teal-400"
                  >
                    View official source <ExternalLink size={11} />
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(deletingConvId)}
        onClose={() => setDeletingConvId(null)}
        onConfirm={async () => {
          if (!deletingConvId) return
          try {
            await assistantService.deleteConversation(deletingConvId)
            if (activeConvId === deletingConvId) startNewChat()
            await loadConversationsList()
            notify({ title: 'Conversation deleted', type: 'info' })
          } catch (err) {
            notify({ title: 'Delete failed', message: err.message, type: 'error' })
          } finally {
            setDeletingConvId(null)
          }
        }}
        title={t('assistant.deleteConvTitle')}
        message={t('medicines.deleteMsg')}
        confirmLabel={t('common.delete')}
      />

      <ConfirmDialog
        open={confirmClearDemo}
        onClose={() => setConfirmClearDemo(false)}
        onConfirm={() => {
          clearDemoChatMessages()
          setConfirmClearDemo(false)
        }}
        title={t('assistant.clearDemoTitle')}
        message={t('assistant.clearDemo')}
        confirmLabel={t('assistant.clearDemo')}
      />
    </div>
  )
}
