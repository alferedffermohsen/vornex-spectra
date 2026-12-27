import { useCallback, useEffect, useRef, useState, lazy, Suspense, type FormEvent, type ChangeEvent, type MouseEvent } from 'react'
import { apiFetch } from './api'
import { notify, type ToastKind } from './ui'
import './App.css'
import Prospects from './Prospects'
import Strategy from './Strategy'
import WebSearchPanel from './WebSearchPanel'
import './Redesign.css'
import './Identity.css'
import './FinalPolish.css'
import './Workspace.css'
import './Studio.css'
import './ChatDark.css'
import './Minimal.css'
import './Compact.css'
import { ArrowLeft, ArrowUpRight, BrainCircuit, ChartNoAxesCombined, Check, ChevronDown, ChevronLeft, CircleHelp, Copy, Download, FileText, FolderOpen, Globe2, History, Image, Link2, LogOut, Menu, MessageSquare, MoreHorizontal, Paperclip, Pencil, Pin, Plus, RefreshCw, Search, ShieldCheck, Sparkles, Square, Target, Trash2, X, Zap } from 'lucide-react'
import { buildAuditMarkdown } from './auditReport'
import ModelPicker, { type ModelSection } from './ModelPicker'
import { artifactIntent, chatIdFromPath, chatPath, fallbackImageModels, fallbackModels, formatMessageTime, isChatRoute, isImageModel, isWebsiteAnalysisRequest, mergeModels, modelFromId, modelName, modelSelectable, nextChatModel, nextImageModel, parseSseFrame, providerForModel, safeSourceUrl, sectionForModel, sortConversations, sourceEvidenceLabel, sourceHost, websiteUrl, type Artifact, type Conversation, type FileItem, type Message, type Model, type ProviderStatuses } from './chatState'
type AuditHistoryItem = { id: string; page_title?: string; final_url?: string; submitted_url?: string; created_at: string; http_status?: number | null; status: string }
type AuditProgress = { percent: number; message: string; stage: string; pages_completed?: number; pages_total?: number; pages_failed?: number; pages_attempted?: number; current_url?: string }

const ChatMarkdown = lazy(() => import('./ChatMarkdown'))
const SendIcon = () => <Zap size={20} aria-hidden="true" fill="currentColor" strokeWidth={1.5}/>
const StopIcon = () => <Square size={16} aria-hidden="true" fill="currentColor" strokeWidth={1.5}/>

function delay(ms: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    if (signal.aborted) { reject(new DOMException('Aborted', 'AbortError')); return }
    const timer = window.setTimeout(() => { signal.removeEventListener('abort', abort); resolve() }, ms)
    const abort = () => { window.clearTimeout(timer); reject(new DOMException('Aborted', 'AbortError')) }
    signal.addEventListener('abort', abort, { once: true })
  })
}

function AuditProgressCard({ progress }: { progress: AuditProgress }) {
  return <div className="audit-progress audit-progress-compact" role="status" aria-live="polite"><div className="audit-progress-heading"><span>{progress.message}</span><b>{progress.percent}%</b></div><div className="audit-progress-track" dir="ltr"><i style={{width: `${progress.percent}%`}}/></div><div className="audit-progress-meta"><span>{progress.pages_completed !== undefined ? `${progress.pages_completed} صفحه بررسی‌شده` : 'در حال آماده‌سازی'}{Boolean(progress.pages_failed) && ` · ${progress.pages_failed} ناموفق`}</span><span>{progress.pages_total ? `هدف: ${progress.pages_total} صفحه` : 'تحلیل تجاری و جمع‌بندی'}</span></div>{progress.current_url && <small className="audit-progress-url" dir="ltr">{progress.current_url}</small>}</div>
}

async function readApiJson(response: Response): Promise<any> {
  const raw = await response.text()
  try {
    return JSON.parse(raw)
  } catch {
    if (response.status >= 500) throw new Error('سرویس در حال حاضر در دسترس نیست؛ لطفاً کمی بعد دوباره تلاش کن.')
    const type = response.headers.get('content-type') || 'unknown'
    throw new Error(`پاسخ سرور JSON معتبر نیست (HTTP ${response.status}; ${type}).`)
  }
}

const apiErrorMessage = (code: string | undefined, fallback: string) => ({
  api_unavailable: 'سرویس در حال حاضر در دسترس نیست؛ لطفاً کمی بعد دوباره تلاش کن.',
  ai_rate_limited: 'محدودیت موقت درخواست‌های ارائه‌دهنده فعال شده؛ کمی بعد دوباره تلاش کن.',
  ai_provider_error: 'سرویس هوش مصنوعی فعلاً پاسخ‌گو نیست؛ دوباره تلاش کن یا مدل دیگری انتخاب کن.',
  ai_provider_not_configured: 'کلید API هوش مصنوعی تنظیم نشده.',
  ai_not_configured: 'کلید API ارائه‌دهنده انتخاب‌شده تنظیم نشده است.',
  model_not_available: 'این مدل پشتیبانی نمی‌شود؛ مدل دیگری انتخاب کن.',
  no_configured_models: 'هیچ مدل فعالی متصل نیست؛ کلید ارائه‌دهنده را در تنظیمات سرور بررسی کن.',
  audit_ids_required: 'ابتدا حداقل یک گزارش را انتخاب کن.',
  invalid_audit_ids: 'شناسه گزارش معتبر نیست؛ فهرست را دوباره بارگذاری کن.',
  audit_not_found: 'این گزارش پیدا نشد؛ ممکن است قبلاً حذف شده باشد.',
  audit_busy: 'بررسی دیگری در حال اجراست؛ چند ثانیه بعد دوباره تلاش کن.',
  audit_cancelled: 'بررسی سایت به درخواست شما متوقف شد.',
  invalid_url: 'نشانی وب‌سایت معتبر نیست؛ یک لینک کامل با https:// وارد کن.',
  dns_resolution_failed: 'دامنه پیدا نشد؛ آدرس وب‌سایت را بررسی کن.',
  target_not_public: 'فقط وب‌سایت‌های عمومی قابل بررسی‌اند.',
  port_not_allowed: 'فقط پورت‌های استاندارد وب‌سایت مجازند؛ لینک را بدون پورت غیرعادی وارد کن.',
  sensitive_query_not_allowed: 'این لینک شامل اطلاعات حساس است؛ نشانی عمومی بدون کلید یا توکن وارد کن.',
  robots_disallowed: 'این وب‌سایت در robots.txt دسترسی خزنده به این صفحه را مسدود کرده است.',
  robots_unavailable: 'فایل robots.txt در دسترس نبود؛ برای رعایت دسترسی سایت، خزش انجام نشد.',
  website_unreachable: 'ارتباط با وب‌سایت برقرار نشد یا پاسخ آن در زمان مجاز دریافت نشد.',
  website_response_unavailable: 'وب‌سایت پاسخ HTML قابل بررسی برنگرداند.',
  unsupported_content_type: 'این نشانی HTML وب‌سایت نیست؛ یک صفحه عمومی سایت را وارد کن.',
  browser_inspection_failed: 'مرورگر نتوانست بررسی صفحه را کامل کند؛ دوباره تلاش کن.',
  inspection_failed: 'بررسی سایت با خطا مواجه شد؛ دوباره تلاش کن.',
  crawl_failed: 'خزش سایت کامل نشد؛ دوباره تلاش کن.',
  worker_start_failed: 'اجرای بررسی سایت آغاز نشد؛ دوباره تلاش کن.',
  authentication_required: 'نشست منقضی شده؛ دوباره وارد شو.',
  prompt_required: 'لطفاً پیام یا فایلی برای ارسال وارد کن.',
  prompt_too_long: 'پیام بسیار طولانی است؛ آن را کوتاه‌تر کن.',
  request_limit_exceeded: 'حجم درخواست یا فایل‌ها بیش از حد مجاز است.',
  conversation_not_found: 'این گفتگو پیدا نشد یا به حساب دیگری تعلق دارد.',
} as Record<string, string>)[code || ''] || fallback || code

const starter = [
  { icon: Globe2, title: 'تحلیل وب‌سایت', description: 'بررسی فرصت‌های تجاری، تجربه کاربری و ایرادهای فنی' },
  { icon: Target, title: 'ارزیابی مشتری بالقوه', description: 'شناخت شرکت، سنجش تناسب و پیشنهاد پیام اولیه' },
  { icon: Image, title: 'تولید تصویر', description: 'ساخت تصویر با مدل‌های هوش مصنوعی' },
  { icon: Search, title: 'جست‌وجوی وب', description: 'آخرین اخبار و منابع عمومی را درباره موضوع دلخواهت جست‌وجو کن' },
]

function App() {
  const [workspace, setWorkspace] = useState<'chat' | 'prospects' | 'strategy'>('chat')
  const [authLoading, setAuthLoading] = useState(true)
  const [authUser, setAuthUser] = useState<string | null>(null)
  const [authError, setAuthError] = useState('')
  const [authBusy, setAuthBusy] = useState(false)
  const [loginUsername, setLoginUsername] = useState('')
  const [loginPassword, setLoginPassword] = useState('')
  const [messages, setMessages] = useState<Message[]>([])
  const [prompt, setPrompt] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [quickUrl, setQuickUrl] = useState('')
  const [models, setModels] = useState<Model[]>(fallbackModels)
  const [imageModels, setImageModels] = useState<Model[]>(fallbackImageModels)
  const [model, setModel] = useState('gemini-3.8-flash')
  const [defaultModel, setDefaultModel] = useState('gemini-3.8-flash')
  const [defaultImageModel, setDefaultImageModel] = useState(fallbackImageModels[0].id)
  const [modelProvider, setModelProvider] = useState<ModelSection>('gemini')
  const [modelLoading, setModelLoading] = useState(true)
  const [modelCatalogueError, setModelCatalogueError] = useState(false)
  const [providerStatuses, setProviderStatuses] = useState<ProviderStatuses>({})
  const [webSearch, setWebSearch] = useState<'auto' | 'on' | 'off'>('auto')
  const [thinking, setThinking] = useState(false)
  const [webSearchOpen, setWebSearchOpen] = useState(false)
  const closeWebSearch = useCallback(() => setWebSearchOpen(false), [])
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [current, setCurrent] = useState<string | null>(() => chatIdFromPath(window.location.pathname))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [modelOpen, setModelOpen] = useState(false)
  const [sidebar, setSidebar] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [historyMenu, setHistoryMenu] = useState<string | null>(null)
  const [historyMenuPosition, setHistoryMenuPosition] = useState({ top: 0, left: 0 })
  const [historyBusy, setHistoryBusy] = useState<string | null>(null)
  const [deleteTarget, setDeleteTarget] = useState<Conversation | null>(null)
  const [copiedAction, setCopiedAction] = useState<string | null>(null)
  const [toast, setToast] = useState<{ message: string; kind: ToastKind } | null>(null)
  const [helpOpen, setHelpOpen] = useState(false)
  const [aiReviewBusy, setAiReviewBusy] = useState(false)
  const [auditProgress, setAuditProgress] = useState<AuditProgress | null>(null)
  const [auditHistoryOpen, setAuditHistoryOpen] = useState(false)
  const [auditHistory, setAuditHistory] = useState<AuditHistoryItem[]>([])
  const [auditHistoryTotal, setAuditHistoryTotal] = useState(0)
  const [auditHistoryBusy, setAuditHistoryBusy] = useState(false)
  const [selectedAuditIds, setSelectedAuditIds] = useState<string[]>([])
  const [auditDeleteBusy, setAuditDeleteBusy] = useState(false)
  const [auditError, setAuditError] = useState('')
  const [auditDeleteTarget, setAuditDeleteTarget] = useState<{ ids: string[]; all: boolean } | null>(null)
  const auditDialogRef = useRef<HTMLElement>(null)
  const auditHistoryRequest = useRef(0)
  const auditDeleteLock = useRef(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const historyMenuRef = useRef<HTMLDivElement>(null)
  const modelMenuRef = useRef<HTMLDivElement>(null)
  const deleteDialogRef = useRef<HTMLElement>(null)
  const deleteTriggerRef = useRef<HTMLElement | null>(null)
  const openChatRequest = useRef(0)
  const sessionEpoch = useRef(0)
  const sendAbort = useRef<AbortController | null>(null)
  const sendOperation = useRef<string | null>(null)
  const auditAbort = useRef<AbortController | null>(null)
  const auditOperation = useRef<string | null>(null)
  const auditStage = useRef<'crawl' | 'ai' | 'saving'>('crawl')
  const routeRef = useRef<string | null>(chatIdFromPath(window.location.pathname))
  const newChatRequests = useRef(new Map<string, Promise<string | null>>())
  const initialRoute = useRef(false)
  const persistedChats = useRef(new Set<string>())
  const lastChatModel = useRef('gemini-3.8-flash')
  const modelRequest = useRef(0)
  const selectionTouched = useRef(false)

  const cancelOperation = (id: string | null, audit = false) => {
    if (!id) return
    const request = (url: string) => { void apiFetch(url, { method: 'POST', keepalive: true }).catch(() => {}) }
    request('/api/ai/operations/' + id + '/cancel/')
    if (audit) request('/api/audits/' + id + '/cancel/')
  }

  const stop = () => {
    if (sendAbort.current) {
      const id = sendOperation.current
      sendAbort.current.abort(); sendAbort.current = null; sendOperation.current = null
      cancelOperation(id)
      setMessages(value => value.filter(message => message.role !== 'assistant' || message.text.trim() || message.artifacts?.length))
      setBusy(false)
    }
    if (auditAbort.current) {
      const id = auditOperation.current
      auditAbort.current.abort(); auditAbort.current = null; auditOperation.current = null
      cancelOperation(id, auditStage.current === 'crawl')
      setAiReviewBusy(false); setAuditProgress(null)
    }
    notify('درخواست به دستور شما متوقف شد.', 'info')
  }

  const rememberModel = useCallback((id: string) => {
    const item = modelFromId(id)
    if (!item) return
    if (isImageModel(item)) setImageModels(current => mergeModels([item], current))
    else setModels(current => mergeModels([item], current))
  }, [])

  const checkSession = async () => {
    try {
      const response = await apiFetch('/api/auth/session/')
      if (!response.ok) throw new Error(response.status >= 500
        ? 'سرویس در حال حاضر در دسترس نیست؛ لطفاً کمی بعد دوباره تلاش کن.'
        : 'بررسی نشست کاربر ناموفق بود.')
      const data = await readApiJson(response)
      setAuthUser(data.authenticated ? data.username : null)
      setAuthError('')
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'ارتباط با سرور برای بررسی نشست برقرار نشد.')
    } finally {
      setAuthLoading(false)
    }
  }

  const submitLogin = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (authBusy) return
    setAuthBusy(true)
    setAuthError('')
    try {
      const response = await apiFetch('/api/auth/login/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: loginUsername, password: loginPassword }),
      })
      const data = await readApiJson(response)
      if (!response.ok) {
        if (response.status >= 500 || data.error === 'api_unavailable') throw new Error(apiErrorMessage('api_unavailable', ''))
        if (data.error === 'too_many_attempts') throw new Error('تعداد تلاش‌های ورود زیاد بود؛ لطفاً ۱۵ دقیقه بعد دوباره تلاش کن.')
        if (data.error === 'csrf_failed') throw new Error('نشست امن منقضی شد؛ لطفاً دوباره تلاش کن.')
        throw new Error(data.error === 'invalid_credentials'
          ? 'نام کاربری یا رمز عبور اشتباه است.'
          : 'ورود به SPECTRA انجام نشد.')
      }
      if (data.authenticated !== true) throw new Error('ورود به SPECTRA تأیید نشد؛ لطفاً دوباره تلاش کن.')
      setLoginPassword('')
      sessionEpoch.current += 1
      setAuthUser(data.username || loginUsername.trim())
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : 'ورود ناموفق بود.')
    } finally {
      setAuthBusy(false)
    }
  }

  const signOut = async () => {
    try {
      const response = await apiFetch('/api/auth/logout/', { method: 'POST' })
      if (!response.ok) throw new Error('خروج از حساب انجام نشد.')
      sessionEpoch.current += 1
      openChatRequest.current += 1
      if (sendAbort.current) { cancelOperation(sendOperation.current); sendAbort.current.abort(); sendAbort.current = null; sendOperation.current = null }
      if (auditAbort.current) { cancelOperation(auditOperation.current, auditStage.current === 'crawl'); auditAbort.current.abort(); auditAbort.current = null; auditOperation.current = null }
      setAuthUser(null)
      setWorkspace('chat')
      setMessages([])
      setCurrent(null)
      setConversations([])
      setModel('')
      setDefaultModel('')
      setDefaultImageModel(fallbackImageModels[0].id)
      setModels(fallbackModels)
      setImageModels(fallbackImageModels)
      setModelProvider('gemini')
      setModelLoading(true)
      setModelCatalogueError(false)
      setProviderStatuses({})
      lastChatModel.current = 'gemini-3.8-flash'
      selectionTouched.current = false
      modelRequest.current += 1
      setPrompt('')
      setFiles([])
      setQuickUrl('')
      setWebSearch('auto')
      setThinking(false)
      setWebSearchOpen(false)
      setHistoryMenu(null)
      setModelOpen(false)
      setEditing(null)
      setHistoryBusy(null)
      setDeleteTarget(null)
      setSidebar(false)
      setHelpOpen(false)
      setAuditHistoryOpen(false)
      setAuditHistory([])
      setAuditHistoryTotal(0)
      setSelectedAuditIds([])
      setAuditHistoryBusy(false)
      setAuditDeleteBusy(false)
      setAuditError('')
      setAuditDeleteTarget(null)
      auditDeleteLock.current = false
      auditHistoryRequest.current += 1
      setAiReviewBusy(false)
      setAuditProgress(null)
      setBusy(false)
      setError('')
      routeRef.current = null
      initialRoute.current = false
      persistedChats.current.clear()
      newChatRequests.current.clear()
      if (window.location.pathname !== '/') window.history.replaceState(null, '', '/')
      notify('از حساب کاربری خارج شدی.', 'success')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خروج از حساب ناموفق بود.')
    }
  }

  const refresh = useCallback(() => {
    const epoch = sessionEpoch.current
    return apiFetch('/api/ai/conversations/')
      .then(response => response.ok ? response.json() : null)
      .then(data => { if (epoch === sessionEpoch.current && data?.items) setConversations(sortConversations(data.items)) })
      .catch(() => {})
  }, [])

  const copyText = async (text: string, actionId: string) => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text)
      } else {
        const element = document.createElement('textarea')
        element.value = text
        element.style.position = 'fixed'
        element.style.opacity = '0'
        document.body.appendChild(element)
        element.select()
        const copied = document.execCommand('copy')
        element.remove()
        if (!copied) throw new Error('copy_failed')
      }
      setCopiedAction(actionId)
      window.setTimeout(() => setCopiedAction(value => value === actionId ? null : value), 1800)
    } catch {
      setError('کپی متن انجام نشد. متن را می‌توانی به‌صورت دستی انتخاب کنی.')
    }
  }

  useEffect(() => {
    const timer = window.setTimeout(() => void checkSession(), 0)
    return () => window.clearTimeout(timer)
  }, [])

  useEffect(() => {
    if (!helpOpen) return
    const dialog = document.querySelector<HTMLElement>('.help-dialog')
    const previous = document.activeElement as HTMLElement | null
    const focusable = () => Array.from(dialog?.querySelectorAll<HTMLElement>(
      'button:not([disabled]),a[href],input:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])',
    ) || []).filter(element => element.offsetParent !== null)
    ;(focusable()[0] || dialog)?.focus()
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setHelpOpen(false)
        return
      }
      if (event.key !== 'Tab') return
      const items = focusable()
      if (!items.length) {
        event.preventDefault()
      } else if (event.shiftKey && document.activeElement === items[0]) {
        event.preventDefault()
        items[items.length - 1].focus()
      } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
        event.preventDefault()
        items[0].focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('keydown', onKeyDown)
      if (previous?.isConnected) previous.focus()
    }
  }, [helpOpen])

  useEffect(() => {
    if (!auditHistoryOpen) return
    const dialog = auditDialogRef.current
    const previous = document.activeElement as HTMLElement | null
    const focusable = () => Array.from(dialog?.querySelectorAll<HTMLElement>('button:not([disabled]),input:not([disabled]),a[href]') || []).filter(element => element.offsetParent !== null)
    focusable()[0]?.focus()
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        if (auditDeleteTarget) setAuditDeleteTarget(null)
        else setAuditHistoryOpen(false)
      }
      if (event.key !== 'Tab') return
      const items = focusable()
      if (!items.length) { event.preventDefault(); return }
      if (event.shiftKey && document.activeElement === items[0]) { event.preventDefault(); items[items.length - 1].focus() }
      else if (!event.shiftKey && document.activeElement === items[items.length - 1]) { event.preventDefault(); items[0].focus() }
    }
    document.addEventListener('keydown', keyboard)
    return () => { document.removeEventListener('keydown', keyboard); if (previous?.isConnected) previous.focus() }
  }, [auditHistoryOpen, auditDeleteTarget])

  useEffect(() => {
    if (!historyMenu && !modelOpen) return
    const outside = (event: PointerEvent) => {
      const target = event.target as HTMLElement
      if (historyMenu && !historyMenuRef.current?.contains(target) && !target.closest('[data-history-trigger]')) setHistoryMenu(null)
      if (modelOpen && !modelMenuRef.current?.contains(target) && !target.closest('.model-picker')) setModelOpen(false)
    }
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setHistoryMenu(null); setModelOpen(false) }
    }
    const resize = () => { setHistoryMenu(null); setModelOpen(false) }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', keyboard)
    window.addEventListener('resize', resize)
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', keyboard); window.removeEventListener('resize', resize) }
  }, [historyMenu, modelOpen])

  useEffect(() => {
    if (!deleteTarget) return
    const dialog = deleteDialogRef.current
    const buttons = () => Array.from(dialog?.querySelectorAll<HTMLButtonElement>('button:not([disabled])') || [])
    buttons()[0]?.focus()
    const keyboard = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { event.preventDefault(); setDeleteTarget(null); return }
      if (event.key !== 'Tab') return
      const items = buttons()
      if (!items.length) { event.preventDefault(); return }
      if (event.shiftKey && document.activeElement === items[0]) { event.preventDefault(); items[items.length - 1].focus() }
      else if (!event.shiftKey && document.activeElement === items[items.length - 1]) { event.preventDefault(); items[0].focus() }
    }
    document.addEventListener('keydown', keyboard)
    return () => { document.removeEventListener('keydown', keyboard); if (deleteTriggerRef.current?.isConnected) deleteTriggerRef.current.focus(); else document.querySelector<HTMLButtonElement>('.new-chat')?.focus() }
  }, [deleteTarget])

  useEffect(() => {
    const onToast = (event: Event) => {
      const detail = (event as CustomEvent<{ message: string; kind?: ToastKind }>).detail
      if (!detail?.message) return
      setToast({ message: detail.message, kind: detail.kind || 'success' })
      window.setTimeout(() => setToast(value => value?.message === detail.message ? null : value), 3600)
    }
    window.addEventListener('spectra:toast', onToast)
    return () => window.removeEventListener('spectra:toast', onToast)
  }, [])

  useEffect(() => {
    if (error) notify(error, 'error')
  }, [error])

  const loadModels = useCallback(async (chooseProvider = false) => {
    const epoch = sessionEpoch.current
    const request = ++modelRequest.current
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 18000)
    const active = () => epoch === sessionEpoch.current && request === modelRequest.current
    setModelLoading(true)
    setModelCatalogueError(false)
    try {
      const response = await apiFetch('/api/ai/models/', { signal: controller.signal })
      if (!response.ok) throw new Error('model_catalogue_unavailable')
      const data = await readApiJson(response)
      if (!active()) return
      if (!Array.isArray(data?.models)) throw new Error('invalid_model_catalogue')
      if (data.providers && typeof data.providers === 'object' && !Array.isArray(data.providers)) setProviderStatuses(data.providers)
      else setProviderStatuses({})
      const list = mergeModels(data.models, [...(Array.isArray(data.catalogue) ? data.catalogue : []), ...fallbackModels])
      const images = mergeModels(Array.isArray(data.image_models) ? data.image_models : [], fallbackImageModels).filter(isImageModel)
      setModels(current => mergeModels(list, current).filter(item => !isImageModel(item)))
      setImageModels(current => mergeModels(images, current).filter(isImageModel))
      const nextDefault = data.default_model || data.models.find((item: Model) => modelSelectable(item) && !isImageModel(item))?.id || nextChatModel('', '', list)
      const nextImage = data.default_image_model || nextImageModel('', '', images)
      setDefaultModel(nextDefault)
      setDefaultImageModel(nextImage)
      if (nextDefault && !selectionTouched.current && !isImageModel(nextDefault)) lastChatModel.current = nextDefault
      setModel(current => {
        if (chooseProvider && !selectionTouched.current && nextDefault) return nextDefault
        const dynamic = current ? modelFromId(current) : null
        if (dynamic && !list.some(item => item.id === current) && !images.some(item => item.id === current)) return current
        return isImageModel(current) ? nextImageModel(current, nextImage, images) : nextChatModel(current, nextDefault, list)
      })
      if (chooseProvider && nextDefault && !selectionTouched.current) setModelProvider(providerForModel(nextDefault))
    } catch {
      if (active()) {
        setModelCatalogueError(true)
        setProviderStatuses({})
        setModels(current => mergeModels([], [...current, ...fallbackModels]))
        setImageModels(current => mergeModels([], [...current, ...fallbackImageModels]).filter(isImageModel))
        setModel(current => current || nextChatModel('', '', fallbackModels))
        setDefaultModel(current => current || nextChatModel('', '', fallbackModels))
      }
    } finally {
      window.clearTimeout(timer)
      if (active()) setModelLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!authUser) return
    const timer = window.setTimeout(() => void loadModels(true), 0)
    refresh()
    return () => window.clearTimeout(timer)
  }, [authUser, refresh, loadModels])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, busy])

  const navigateToChat = useCallback((id: string, replace = false) => {
    if (!id) return
    routeRef.current = id
    setCurrent(id)
    const path = chatPath(id)
    if (path !== '/' && window.location.pathname !== path) window.history[replace ? 'replaceState' : 'pushState']({ chatId: id }, '', path)
  }, [])

  const createChat = useCallback((replace = false): Promise<string | null> => {
    const id = crypto.randomUUID()
    const epoch = sessionEpoch.current
    const selected = nextChatModel(model, defaultModel, models)
    navigateToChat(id, replace)
    setMessages([])
    setPrompt('')
    setFiles([])
    setError('')
    setModel(selected)
    setModelProvider(providerForModel(selected))
    if (selected && !isImageModel(selected)) lastChatModel.current = selected
    const request = (async () => {
      try {
        const response = await apiFetch('/api/ai/conversations/', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, model: selected }) })
        const data = await readApiJson(response)
        if (epoch !== sessionEpoch.current) return null
        if (!response.ok) throw new Error(apiErrorMessage(data.error, 'ایجاد گفتگو ناموفق بود.'))
        persistedChats.current.add(id)
        const conversation = { id, title: data.title || 'گفتگوی جدید', model: data.model ?? selected, pinned: data.pinned || false, created_at: data.created_at, updated_at: data.updated_at }
        setConversations(items => sortConversations([conversation, ...items.filter(item => item.id !== id)]))
        return id
      } catch (err) {
        if (epoch === sessionEpoch.current && routeRef.current === id) setError(err instanceof Error ? err.message : 'ایجاد گفتگو ناموفق بود.')
        return null
      }
    })()
    newChatRequests.current.set(id, request)
    void request.finally(() => { if (newChatRequests.current.get(id) === request) newChatRequests.current.delete(id) })
    return request
  }, [defaultModel, model, models, navigateToChat])

  const newChat = useCallback(() => {
    if (busy || aiReviewBusy) return
    openChatRequest.current += 1
    setWorkspace('chat')
    setModelOpen(false)
    setHistoryMenu(null)
    setEditing(null)
    setSidebar(false)
    void createChat()
  }, [busy, aiReviewBusy, createChat])

  useEffect(() => {
    if (!authUser) return
    const shortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); newChat() }
    }
    document.addEventListener('keydown', shortcut)
    return () => document.removeEventListener('keydown', shortcut)
  }, [authUser, newChat])

  const openChat = useCallback(async (id: string, navigate = true) => {
    if (!chatIdFromPath(chatPath(id))) return
    if (sendAbort.current) { cancelOperation(sendOperation.current); sendAbort.current.abort(); sendAbort.current = null; sendOperation.current = null; setBusy(false) }
    if (auditAbort.current) { cancelOperation(auditOperation.current, auditStage.current === 'crawl'); auditAbort.current.abort(); auditAbort.current = null; auditOperation.current = null; setAiReviewBusy(false); setAuditProgress(null) }
    const requestId = ++openChatRequest.current
    const epoch = sessionEpoch.current
    if (navigate) navigateToChat(id)
    else { routeRef.current = id; setCurrent(id) }
    setModelOpen(false)
    setHistoryMenu(null)
    setEditing(null)
    setSidebar(false)
    setWorkspace('chat')
    setError('')
    setPrompt('')
    setFiles([])
    setMessages([])
    try {
      const response = await apiFetch('/api/ai/conversations/' + id + '/')
      const data = await readApiJson(response)
      if (!response.ok) throw new Error(apiErrorMessage(data.error, 'گفت‌وگو بارگذاری نشد.'))
      if (epoch !== sessionEpoch.current || requestId !== openChatRequest.current) return
      persistedChats.current.add(id)
      setCurrent(data.id || id)
      setMessages(data.messages || [])
      if (data.model) rememberModel(data.model)
      const selected = data.model && modelFromId(data.model) ? data.model : isImageModel(data.model || '') ? nextImageModel(data.model, defaultImageModel, imageModels) : nextChatModel(data.model || '', defaultModel, models)
      setModel(selected)
      if (selected) setModelProvider(sectionForModel(selected))
      if (data.model) selectionTouched.current = true
      if (selected && !isImageModel(selected)) lastChatModel.current = selected
    } catch (err) {
      if (epoch === sessionEpoch.current && requestId === openChatRequest.current) setError(err instanceof Error ? err.message : 'بارگذاری گفت‌وگو ناموفق بود.')
    }
  }, [defaultImageModel, defaultModel, imageModels, models, navigateToChat, rememberModel])

  useEffect(() => {
    if (!authUser || initialRoute.current) return
    const id = chatIdFromPath(window.location.pathname)
    if (!id && !isChatRoute(window.location.pathname) && modelLoading) return
    const timer = window.setTimeout(() => {
      if (initialRoute.current) return
      initialRoute.current = true
      if (id) void openChat(id, false)
      else if (isChatRoute(window.location.pathname)) setError('آدرس گفتگو معتبر نیست.')
      else void createChat(true)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [authUser, createChat, modelLoading, openChat])

  useEffect(() => {
    if (!authUser) return
    const navigate = () => {
      const id = chatIdFromPath(window.location.pathname)
      if (id) void openChat(id, false)
      else if (isChatRoute(window.location.pathname)) setError('آدرس گفتگو معتبر نیست.')
      else {
        openChatRequest.current += 1
        if (sendAbort.current) { cancelOperation(sendOperation.current); sendAbort.current.abort(); sendAbort.current = null; sendOperation.current = null; setBusy(false) }
        if (auditAbort.current) { cancelOperation(auditOperation.current, auditStage.current === 'crawl'); auditAbort.current.abort(); auditAbort.current = null; auditOperation.current = null; setAiReviewBusy(false); setAuditProgress(null) }
        routeRef.current = null
        setCurrent(null)
        setMessages([])
        setPrompt('')
        setFiles([])
        setError('')
        setWorkspace('chat')
      }
    }
    window.addEventListener('popstate', navigate)
    return () => window.removeEventListener('popstate', navigate)
  }, [authUser, openChat])

  const saveModel = (selected: Model) => {
    if (!current || selected.id === model) return
    const id = current
    const epoch = sessionEpoch.current
    void (async () => {
      const pending = newChatRequests.current.get(id)
      if (pending && !(await pending)) return
      if (epoch !== sessionEpoch.current) return
      const response = await apiFetch('/api/ai/conversations/' + id + '/', { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ model: selected.id }) })
      if (epoch !== sessionEpoch.current) return
      if (!response.ok) throw new Error('انتخاب مدل برای این گفتگو ذخیره نشد.')
      setConversations(items => items.map(item => item.id === id ? { ...item, model: selected.id, provider: selected.provider } : item))
    })().catch(err => { if (epoch === sessionEpoch.current) notify(err instanceof Error ? err.message : 'ذخیره انتخاب مدل ناموفق بود.', 'error') })
  }

  const chooseModel = (selected: Model) => {
    if (!modelSelectable(selected)) return
    selectionTouched.current = true
    if (!selected.thinking_supported) setThinking(false)
    if (!isImageModel(selected)) lastChatModel.current = selected.id
    setModel(selected.id)
    setModelProvider(sectionForModel(selected.id))
    setModelOpen(false)
    saveModel(selected)
  }

  const rename = async (id: string) => {
    if (historyBusy || !editTitle.trim()) return
    const epoch = sessionEpoch.current
    setHistoryBusy(id)
    try {
      const response = await apiFetch('/api/ai/conversations/' + id + '/', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: editTitle.trim() }),
      })
      const data = await readApiJson(response)
      if (epoch !== sessionEpoch.current) return
      if (!response.ok) throw new Error('تغییر عنوان گفت‌وگو انجام نشد.')
      setConversations(items => sortConversations(items.map(item => item.id === id ? { ...item, title: data.title || editTitle.trim(), updated_at: data.updated_at || item.updated_at } : item)))
      setEditing(null)
      notify('عنوان گفت‌وگو به‌روزرسانی شد.')
    } catch (err) {
      if (epoch === sessionEpoch.current) setError(err instanceof Error ? err.message : 'تغییر عنوان ناموفق بود.')
    } finally { if (epoch === sessionEpoch.current) setHistoryBusy(null) }
  }

  const togglePin = async (conversation: Conversation) => {
    if (historyBusy) return
    const epoch = sessionEpoch.current
    const pinned = !conversation.pinned
    setHistoryBusy(conversation.id)
    setHistoryMenu(null)
    setConversations(items => sortConversations(items.map(item => item.id === conversation.id ? { ...item, pinned } : item)))
    try {
      const response = await apiFetch('/api/ai/conversations/' + conversation.id + '/', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pinned }),
      })
      const data = await readApiJson(response)
      if (epoch !== sessionEpoch.current) return
      if (!response.ok) throw new Error('تغییر وضعیت سنجاق گفتگو انجام نشد.')
      setConversations(items => sortConversations(items.map(item => item.id === conversation.id ? { ...item, pinned: data.pinned ?? pinned } : item)))
      notify(pinned ? 'گفت‌وگو سنجاق شد.' : 'سنجاق گفتگو برداشته شد.')
    } catch (err) {
      if (epoch === sessionEpoch.current) {
        setConversations(items => sortConversations(items.map(item => item.id === conversation.id ? { ...item, pinned: conversation.pinned } : item)))
        setError(err instanceof Error ? err.message : 'خطا در سنجاق گفتگو.')
      }
    } finally { if (epoch === sessionEpoch.current) setHistoryBusy(null) }
  }

  const remove = async (conversation: Conversation) => {
    if (historyBusy) return
    const epoch = sessionEpoch.current
    setHistoryBusy(conversation.id)
    setHistoryMenu(null)
    try {
      const response = await apiFetch('/api/ai/conversations/' + conversation.id + '/', { method: 'DELETE' })
      const data = response.status === 204 ? { deleted: true } : await readApiJson(response)
      if (epoch !== sessionEpoch.current) return
      if (!response.ok || data.deleted === false) throw new Error('حذف گفت‌وگو انجام نشد.')
      setConversations(items => items.filter(item => item.id !== conversation.id))
      if (current === conversation.id) newChat()
      setDeleteTarget(null)
      notify('گفت‌وگو و پیام‌های آن حذف شد.')
    } catch (err) {
      if (epoch === sessionEpoch.current) setError(err instanceof Error ? err.message : 'حذف گفت‌وگو ناموفق بود.')
    } finally { if (epoch === sessionEpoch.current) setHistoryBusy(null) }
  }

  const showHistoryMenu = (event: MouseEvent<HTMLButtonElement>, conversation: Conversation) => {
    if (historyMenu === conversation.id) { setHistoryMenu(null); return }
    const rect = event.currentTarget.getBoundingClientRect()
    setHistoryMenuPosition({ left: Math.max(8, Math.min(rect.left, window.innerWidth - 190)), top: Math.max(8, Math.min(rect.bottom + 7, window.innerHeight - 150)) })
    setHistoryMenu(conversation.id)
  }

  const downloadFile = async (item: Artifact | FileItem) => {
    try {
      const response = await apiFetch(item.url)
      if (!response.ok) throw new Error('دانلود فایل ناموفق بود؛ دوباره تلاش کن.')
      const blob = await response.blob()
      const href = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = href
      link.download = item.name
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(href), 1500)
    } catch (err) {
      notify(err instanceof Error ? err.message : 'دانلود فایل ناموفق بود.', 'error')
    }
  }

  const addFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files || [])
    const accepted = selected.filter(file => file.size <= 12 * 1024 * 1024)
    if (accepted.length !== selected.length) setError('فایل‌های بزرگ‌تر از ۱۲ مگابایت پذیرفته نمی‌شوند.')
    if (files.length + accepted.length > 5) setError('حداکثر پنج فایل در هر پیام پذیرفته می‌شود.')
    if (files.reduce((total, file) => total + file.size, 0) + accepted.reduce((total, file) => total + file.size, 0) > 20 * 1024 * 1024) {
      setError('حجم مجموع فایل‌ها نباید بیشتر از ۲۰ مگابایت باشد.')
      event.target.value = ''
      return
    }
    setFiles(value => value.concat(accepted).slice(0, 5))
    event.target.value = ''
  }

  const send = async (event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault()
    if (busy || aiReviewBusy) { if (event) stop(); return }
    if (!files.length && isWebsiteAnalysisRequest(prompt) && (!isImageModel(model) || !artifactIntent(prompt))) { void analyzeLink(websiteUrl(prompt)); return }
    if ((modelLoading && !artifactIntent(prompt)) || (!prompt.trim() && (!files.length || isImageModel(model)))) return
    if (!model && !artifactIntent(prompt)) {
      setError('ابتدا یک مدل انتخاب کن.')
      return
    }
    const imageMode = isImageModel(model)
    const text = prompt.trim() || 'فایل‌های پیوست‌شده را تحلیل کن.'
    const selectedFiles = [...files]
    const userId = crypto.randomUUID()
    let streamStarted = false
    setMessages(value => [...value, {
      id: userId, role: 'user', text, created_at: new Date().toISOString(),
      files: selectedFiles.map(file => file.name),
    }])
    setPrompt('')
    setFiles([])
    setError('')
    setBusy(true)

    const form = new FormData()
    form.append('prompt', text)
    form.append('model', model)
    form.append('mode', imageMode ? 'image' : 'chat')
    form.append('stream', '1')
    form.append('web_search', webSearch)
    form.append('thinking_mode', thinking ? 'true' : 'false')
    try { form.append('timezone', Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC') } catch { form.append('timezone', 'UTC') }
    if (current) form.append('conversation_id', current)
    selectedFiles.forEach(file => form.append('files', file))
    const streamId = crypto.randomUUID()
    form.append('operation_id', streamId)
    const epoch = sessionEpoch.current
    const controller = new AbortController()
    sendAbort.current = controller
    sendOperation.current = streamId
    const active = () => epoch === sessionEpoch.current && !controller.signal.aborted && sendAbort.current === controller

    try {
      if (current) {
        const pending = newChatRequests.current.get(current)
        if (pending) await pending
        if (!active()) return
      }
      if (current && !persistedChats.current.has(current)) {
        const saved = await apiFetch('/api/ai/conversations/', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: current, model }), signal: controller.signal })
        const data = await readApiJson(saved)
        if (!saved.ok) throw new Error(apiErrorMessage(data.error, 'ذخیره گفتگو ناموفق بود.'))
        persistedChats.current.add(current)
      }
      const response = await apiFetch('/api/ai/chat/stream/', { method: 'POST', body: form, signal: controller.signal })
      if (!active()) return
      const contentType = response.headers.get('content-type') || ''
      if (!response.ok) {
        let message = 'درخواست ناموفق بود.'
        try {
          const data = await readApiJson(response)
          message = data.detail || (data.error ? apiErrorMessage(data.error, message) : message)
        } catch {}
        throw new Error(message)
      }

      if (contentType.includes('text/event-stream') && response.body) {
        streamStarted = true
        setMessages(value => [...value, { id: streamId, role: 'assistant', text: '', model, created_at: new Date().toISOString(), thinking_mode: thinking }])
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        let streamed = ''
        let completed = false
        const consume = (frame: string) => {
          if (!active()) return
          const eventData = parseSseFrame(frame)
          if (!eventData) return
          if (eventData.type === 'start') {
            if (eventData.conversation_id) { navigateToChat(eventData.conversation_id, !routeRef.current); persistedChats.current.add(eventData.conversation_id) }
            if (typeof eventData.thinking_mode === 'boolean' || eventData.searching) setMessages(value => value.map(message => message.id === streamId ? { ...message, thinking_mode: eventData.thinking_mode ?? message.thinking_mode, search_info: eventData.searching ? { state: 'searching' } : message.search_info } : message))
          } else if (eventData.type === 'sources') {
            setMessages(value => value.map(message => message.id === streamId ? { ...message, sources: eventData.sources || [], search_info: eventData.search_info || {} } : message))
          } else if (eventData.type === 'delta') {
            streamed += eventData.text || ''
            setMessages(value => value.map(message => message.id === streamId ? { ...message, text: streamed } : message))
          } else if (eventData.type === 'replace') {
            streamed = eventData.text || ''
            setMessages(value => value.map(message => message.id === streamId ? { ...message, text: streamed } : message))
          } else if (eventData.type === 'artifacts') {
            setMessages(value => value.map(message => message.id === streamId ? { ...message, artifacts: eventData.artifacts || [] } : message))
          } else if (eventData.type === 'done') {
            completed = true
            if (eventData.conversation_id) { navigateToChat(eventData.conversation_id, !routeRef.current); persistedChats.current.add(eventData.conversation_id) }
            const actual = eventData.model || model
            if (eventData.model) { rememberModel(actual); setModel(actual); setModelProvider(sectionForModel(actual)); if (!isImageModel(actual)) lastChatModel.current = actual }
            if (eventData.model && actual !== model) notify(`پاسخ با مدل ${actual} دریافت شد.`, 'info')
            setMessages(value => value.map(message => message.id === streamId ? { ...message, model: eventData.model || '', provider: eventData.provider || message.provider, created_at: eventData.created_at || message.created_at, sources: eventData.sources || message.sources, search_info: eventData.search_info || message.search_info, thinking_mode: eventData.thinking_mode ?? message.thinking_mode, artifacts: eventData.artifacts || message.artifacts } : message))
            refresh()
          } else if (eventData.type === 'cancelled') {
            completed = true
            setMessages(value => value.filter(message => message.id !== streamId || message.text.trim()))
          } else if (eventData.type === 'error') {
            if (eventData.conversation_id) {
              navigateToChat(eventData.conversation_id, !routeRef.current)
              persistedChats.current.add(eventData.conversation_id)
              refresh()
            }
            throw new Error(eventData.message || 'پاسخ هوش مصنوعی با خطا متوقف شد.')
          }
        }

        while (true) {
          const { value, done } = await reader.read()
          if (!active()) return
          buffer += decoder.decode(value || new Uint8Array(), { stream: !done })
          let boundary: number
          while ((boundary = buffer.indexOf('\n\n')) >= 0) {
            const frame = buffer.slice(0, boundary)
            buffer = buffer.slice(boundary + 2)
            if (frame.trim()) consume(frame)
          }
          if (done) break
        }
        if (buffer.trim()) consume(buffer)
        if (!completed) throw new Error('پاسخ جریانی پیش از تکمیل متوقف شد.')
      } else {
        const data = await readApiJson(response)
        if (!active()) return
        if (data.conversation_id) { navigateToChat(data.conversation_id, !routeRef.current); persistedChats.current.add(data.conversation_id) }
        if (data.model) { rememberModel(data.model); setModel(data.model); setModelProvider(sectionForModel(data.model)); if (!isImageModel(data.model)) lastChatModel.current = data.model }
        setMessages(value => [...value, { id: streamId, role: 'assistant', text: data.text, model: data.model, provider: data.provider, created_at: data.created_at, sources: data.sources, search_info: data.search_info, thinking_mode: data.thinking_mode, artifacts: data.artifacts }])
        refresh()
      }
    } catch (err) {
      if (!active()) return
      setError(err instanceof Error ? err.message : 'ارسال پیام با خطا مواجه شد.')
      setMessages(value => value.filter(message => message.id !== streamId || message.text))
      if (!streamStarted) {
        setMessages(value => value.filter(message => message.id !== userId))
        setPrompt(text)
        setFiles(selectedFiles)
      }
      void loadModels()
    } finally {
      if (sendAbort.current === controller) { sendAbort.current = null; sendOperation.current = null; setBusy(false) }
    }
  }

 const detectedUrl = websiteUrl(prompt)
 const analyzeLink = async (urlOverride?: string) => {
  const targetUrl = websiteUrl(urlOverride || detectedUrl)
  if (!targetUrl || aiReviewBusy || busy) return
  const analysisModel = isImageModel(model) ? lastChatModel.current || defaultModel : model || defaultModel
  const epoch = sessionEpoch.current
  const controller = new AbortController()
  const operationId = crypto.randomUUID()
  auditAbort.current = controller; auditOperation.current = operationId; auditStage.current = 'crawl'
  const active = () => epoch === sessionEpoch.current && !controller.signal.aborted && auditAbort.current === controller
  const signal = controller.signal
  setAiReviewBusy(true); setAuditProgress({percent: 1, stage: 'queued', message: 'در حال آماده‌سازی بررسی سایت'}); setError('')
  try {
   const auditResponse = await apiFetch('/api/audits/crawl/', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url: targetUrl, max_pages: 250, model: analysisModel, operation_id: operationId}), signal})
   let audit = await readApiJson(auditResponse)
   if (!active()) { if (audit?.id && audit.id !== operationId) cancelOperation(audit.id, true); return }
   if (!auditResponse.ok) throw new Error(apiErrorMessage(typeof audit?.error === 'string' ? audit.error : audit?.error?.code, audit?.error?.message || 'بررسی فنی سایت آغاز نشد.'))
   const auditId = audit.id
   if (!auditId) throw new Error('شناسه بررسی از سرور دریافت نشد.')
   auditOperation.current = auditId
   const startedAt = Date.now()
   while (audit.status === 'running') {
    const progress = audit.progress || {}
    setAuditProgress({percent: Math.max(1, Math.min(86, Number(progress.percent) || 1)), stage: progress.stage || 'crawling', message: progress.message || 'در حال بررسی صفحات سایت', pages_completed: progress.pages_completed, pages_failed: progress.pages_failed, pages_attempted: progress.pages_attempted, pages_total: progress.pages_total, current_url: progress.current_url})
    if (Date.now() - startedAt > 15 * 60 * 1000) throw new Error('بررسی بیش از ۱۵ دقیقه طول کشید؛ وضعیت گزارش را از بخش گزارش‌ها بررسی کن.')
    await delay(1200, signal)
    const statusResponse = await apiFetch('/api/audits/' + auditId + '/', {signal})
    audit = await readApiJson(statusResponse)
    if (!active()) return
    if (!statusResponse.ok) throw new Error(apiErrorMessage(typeof audit?.error === 'string' ? audit.error : audit?.error?.code, audit?.error?.message || 'دریافت وضعیت بررسی ناموفق بود.'))
   }
   if (audit.status === 'cancelled') return
   if (audit.status !== 'completed') throw new Error(apiErrorMessage(audit.progress?.error_code || audit.error_code, audit.progress?.message || 'خزش سایت کامل نشد؛ گزارش در تاریخچه با وضعیت خطا ثبت شده است.'))
   const pageCount = audit.result?.crawl?.pages_inspected ?? audit.progress?.pages_completed ?? 0
   const total = audit.result?.crawl?.discovered_urls_total || audit.progress?.pages_total || audit.result?.crawl?.max_pages || 250
   auditStage.current = 'ai'
   setAuditProgress({percent: 88, stage: 'ai_analysis', message: `${pageCount} صفحه بررسی شد؛ در حال تحلیل کیفیت سایت، تجربه کاربری و شواهد فنی`, pages_completed: pageCount, pages_total: total})
   const analysisResponse = await apiFetch('/api/audits/' + auditId + '/analyze/', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({model: analysisModel, operation_id: auditId}), signal})
   let report = await readApiJson(analysisResponse)
   if (!active()) return
   if (report.error === 'operation_cancelled' || report.error === 'audit_cancelled') return
   if (!analysisResponse.ok) {
    report = {executive_summary: 'خزش فنی سایت انجام شد، اما سرویس تحلیل هوشمند در دسترس نبود. یافته‌های فنی مستند و شواهد خام در گزارش حفظ شده‌اند.', opportunities: [], limitations: [apiErrorMessage(report.error, 'تحلیل هوشمند در این نوبت در دسترس نبود.'), 'جمع‌بندی هوشمند و بررسی بصری تولید نشد؛ گزارش فنی بر اساس مشاهدات خودکار ارائه شده است.'], next_step: 'پس از رفع دسترسی ارائه‌دهنده هوش مصنوعی، تحلیل هوشمند همین گزارش را دوباره اجرا کن.'}
   }
   auditStage.current = 'saving'
   setAuditProgress({percent: 96, stage: 'saving', message: 'گزارش آماده شد؛ در حال ذخیره نتیجه تحلیل', pages_completed: pageCount, pages_total: total})
   const lines = buildAuditMarkdown(audit, report)
   const saved = await apiFetch('/api/ai/conversations/from-audit/', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({audit_id: auditId, summary: lines, model: report.model || analysisModel, operation_id: auditId}), signal})
   const chat = await readApiJson(saved)
   if (!active()) return
   if (chat.error === 'operation_cancelled') return
   if (!saved.ok) throw new Error(apiErrorMessage(chat.error, 'ذخیره‌سازی گفتگو موفق نشد.'))
   setAuditProgress({percent: 100, stage: 'completed', message: 'بررسی و تحلیل کامل شد', pages_completed: pageCount, pages_total: total})
   await delay(450, signal)
   if (!active()) return
   navigateToChat(chat.conversation_id); persistedChats.current.add(chat.conversation_id); setModel(nextChatModel(chat.model || '', defaultModel, models)); setMessages(chat.messages || []); setWorkspace('chat'); refresh(); setPrompt(''); setQuickUrl(''); notify('تحلیل ذخیره شد و به گفتگوی اختصاصی متصل شد.', 'success')
  } catch (err) {
   if (active()) setError(err instanceof Error ? err.message : 'تحلیل لینک ناموفق بود.')
  } finally {
   if (auditAbort.current === controller) { auditAbort.current = null; auditOperation.current = null; setAiReviewBusy(false); setAuditProgress(null) }
  }
 }
 const loadAuditHistory=async()=>{
  const epoch=sessionEpoch.current, request=++auditHistoryRequest.current
  setAuditHistoryBusy(true);setAuditError('')
  try{
   const r=await apiFetch('/api/audits/');const d=await readApiJson(r)
   if(epoch!==sessionEpoch.current||request!==auditHistoryRequest.current)return
   if(!r.ok)throw Error(apiErrorMessage(typeof d.error==='string'?d.error:d.error?.code,'دریافت گزارش‌ها ناموفق بود.'))
   setAuditHistory(Array.isArray(d.items)?d.items:[]);setAuditHistoryTotal(typeof d.total==='number'?d.total:Array.isArray(d.items)?d.items.length:0);setSelectedAuditIds([])
  }catch(e){if(epoch===sessionEpoch.current&&request===auditHistoryRequest.current)setAuditError(e instanceof Error?e.message:'دریافت گزارش‌ها ناموفق بود.')}
  finally{if(epoch===sessionEpoch.current&&request===auditHistoryRequest.current)setAuditHistoryBusy(false)}
 }
 const openAuditHistory=()=>{setAuditHistoryOpen(true);setSelectedAuditIds([]);setAuditDeleteTarget(null);void loadAuditHistory()}
 const toggleAuditSelection=(id:string)=>setSelectedAuditIds(v=>v.includes(id)?v.filter(x=>x!==id):[...v,id])
 const requestAuditDelete=(ids:string[],all=false)=>{if(auditDeleteLock.current||(!all&&!ids.length))return;setAuditError('');setAuditDeleteTarget({ids,all})}
 const deleteSelectedAudits=async()=>{
  if(auditDeleteLock.current||!auditDeleteTarget)return
  const target=auditDeleteTarget,epoch=sessionEpoch.current
  auditDeleteLock.current=true;setAuditDeleteBusy(true);setAuditError('')
  try{
   const path=target.ids.length===1&&!target.all?'/api/audits/'+target.ids[0]+'/':'/api/audits/'
   const r=await apiFetch(path,{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify(target.all?{all:true}:{ids:target.ids})})
   const d=await readApiJson(r)
   if(epoch!==sessionEpoch.current)return
   if(!r.ok)throw Error(apiErrorMessage(typeof d.error==='string'?d.error:d.error?.code,'حذف گزارش‌ها ناموفق بود.'))
   const deletedIds=Array.isArray(d.deleted_ids)?d.deleted_ids:target.ids
   const count=typeof d.deleted==='number'?d.deleted:d.deleted===true?1:deletedIds.length
   if(d.deleted===false||(!target.all&&count===0))throw Error('گزارشی حذف نشد؛ فهرست را دوباره بارگذاری کن.')
   setAuditHistory(v=>target.all?[]:v.filter(item=>!deletedIds.includes(item.id)))
   setSelectedAuditIds(v=>v.filter(id=>!deletedIds.includes(id)))
   setAuditDeleteTarget(null)
   notify(count+' گزارش حذف شد.','success')
   void loadAuditHistory()
  }catch(err){if(epoch===sessionEpoch.current){setAuditError(err instanceof Error?err.message:'حذف گزارش‌ها ناموفق بود.');setAuditDeleteTarget(null)}}
  finally{if(epoch===sessionEpoch.current){auditDeleteLock.current=false;setAuditDeleteBusy(false)}}
 }
 const reopenAudit=async(id:string)=>{const epoch=sessionEpoch.current;try{const r=await apiFetch('/api/audits/'+id+'/');const d=await readApiJson(r);if(epoch!==sessionEpoch.current)return;if(!r.ok)throw Error(d.error||'بازکردن گزارش ناموفق بود.');const result=d.result||{},ai=result.ai_analysis;if(result.conversation_id){await openChat(result.conversation_id)}else{const lines=buildAuditMarkdown(d,ai||{});const saved=await apiFetch('/api/ai/conversations/from-audit/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({audit_id:id,summary:lines,model:ai?.model||model})});const chat=await readApiJson(saved);if(epoch!==sessionEpoch.current)return;if(!saved.ok)throw Error(chat.error||'ذخیره گفتگو ناموفق بود.');navigateToChat(chat.conversation_id);persistedChats.current.add(chat.conversation_id);setModel(nextChatModel(chat.model||'',defaultModel,models));setMessages(chat.messages||[]);refresh()}if(epoch===sessionEpoch.current){setWorkspace('chat');setAuditHistoryOpen(false)}}catch(e){if(epoch===sessionEpoch.current)setAuditError(e instanceof Error?e.message:'بازکردن گزارش ناموفق بود.')}}
 const applyStarter=(text:string)=>{setPrompt(text);document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()}
 const imageMode=isImageModel(model)
 const modelAvailable=models.some(item=>item.id===model&&modelSelectable(item))||imageModels.some(item=>item.id===model&&modelSelectable(item))
 const thinkingAvailable=!imageMode&&models.some(item=>item.id===model&&item.thinking_supported===true)
 const localArtifact=Boolean(artifactIntent(prompt))
 const enterImageMode=()=>{const selected=nextImageModel(model,defaultImageModel,imageModels);if(selected){selectionTouched.current=true;if(!isImageModel(model))lastChatModel.current=model;const item=imageModels.find(item=>item.id===selected);setModel(selected);setModelProvider('image');setThinking(false);setFiles([]);setModelOpen(false);if(item)saveModel(item);window.setTimeout(()=>document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(),0)}}
 const exitImageMode=()=>{const selected=nextChatModel(lastChatModel.current,defaultModel,models);if(selected){selectionTouched.current=true;const item=models.find(item=>item.id===selected);setModel(selected);setModelProvider(sectionForModel(selected));setModelOpen(false);if(item)saveModel(item);window.setTimeout(()=>document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(),0)}}
 const historyMenuConversation=conversations.find(item=>item.id===historyMenu)
 if(authLoading)return <div className="auth-loading" dir="rtl"><div className="auth-orb">V</div><p>در حال بررسی نشست امن...</p></div>
 if(!authUser)return <main className="auth-screen" dir="rtl">{toast&&<div className={"spectra-toast "+toast.kind} role="status" aria-live="polite"><span>{toast.kind==='success'?<Check size={17}/>:toast.kind==='error'?<X size={17}/>:<CircleHelp size={17}/>}</span>{toast.message}<button onClick={()=>setToast(null)} aria-label="بستن"><X size={16}/></button></div>}<form className="auth-card"  onSubmit={submitLogin}><div className="auth-brand"><span>V</span><div><b>VORNEX.</b><small>S P E C T R A</small></div></div><p className="auth-kicker">PRIVATE OWNER WORKSPACE</p><h1>ورود به SPECTRA</h1><p className="auth-description">این محیط خصوصی است. برای دسترسی، با حساب مالک وارد شوید.</p>{authError&&<div className="auth-error" role="alert">{authError}</div>}<label><span>نام کاربری</span><input autoComplete="username" value={loginUsername} onChange={e=>setLoginUsername(e.target.value)} required/></label><label><span>رمز عبور</span><input type="password" autoComplete="current-password" value={loginPassword} onChange={e=>setLoginPassword(e.target.value)} required/></label><button type="submit" disabled={authBusy||!loginUsername.trim()||!loginPassword}>{authBusy?'در حال ورود...':'ورود امن'}</button><small>حساب عمومی وجود ندارد؛ حساب مالک باید از طریق مدیریت محلی Django ساخته شود.</small></form></main>
 return <div className="app-shell" dir="rtl">
  <aside className={'sidebar '+(sidebar?'sidebar-open':'')}>
   <div className="sidebar-resize-handle" role="separator" aria-orientation="vertical" aria-label="Resize sidebar" onPointerDown={event=>{event.preventDefault();const el=event.currentTarget.parentElement;if(!el)return;const x=event.clientX;const w=el.getBoundingClientRect().width;const move=(e:PointerEvent)=>{const n=Math.max(220,Math.min(440,w+x-e.clientX));el.style.width=n+"px";el.style.flexBasis=n+"px"};const up=()=>{window.removeEventListener("pointermove",move);window.removeEventListener("pointerup",up)};window.addEventListener("pointermove",move);window.addEventListener("pointerup",up,{once:true})}}/><div className="brand"><div className="brand-logo"><Sparkles size={22}/><span/></div><div><b>VORNEX<span>.</span></b><small>S P E C T R A</small></div><button className="mobile-close" aria-label="بستن منوی کناری" onClick={()=>setSidebar(false)}><X size={21}/></button></div>
   <button className="new-chat" onClick={newChat} disabled={busy||aiReviewBusy}><span><Plus size={19}/></span> گفتگوی جدید <kbd>⌘ K</kbd></button>
   <button className="sidebar-audit-button" onClick={()=>void openAuditHistory()}><FolderOpen size={17}/> گزارش‌های بررسی سایت <ChevronLeft size={15}/></button>
   <div className="section-label">فضای کاری</div><button className={'nav-active '+(workspace==='chat'?'':'nav-secondary')} onClick={()=>setWorkspace('chat')}><span><Sparkles size={18}/></span> دستیار هوشمند <i>01</i></button><button className={'nav-active '+(workspace==='prospects'?'':'nav-secondary')} onClick={()=>setWorkspace('prospects')}><span><Target size={18}/></span> مشتریان بالقوه <i>02</i></button>
   <button className={'nav-active nav-strategy '+(workspace==='strategy'?'':'nav-secondary')} onClick={()=>setWorkspace('strategy')}><span><ChartNoAxesCombined size={18}/></span> حافظه راهبردی و تحلیل نتایج <i>03</i></button>
   <div className="section-label history-label">گفتگوهای اخیر <span>{conversations.length}</span></div>
   <div className="history-list">{conversations.length===0?<p className="empty-history">هنوز گفتگویی ثبت نشده</p>:conversations.map(c=><div className={'history-row '+(current===c.id?'selected':'')} key={c.id}>
    {editing===c.id?<div className="history-edit"><input autoFocus aria-label="عنوان گفتگو" maxLength={180} value={editTitle} onChange={e=>setEditTitle(e.target.value)} onKeyDown={e=>{if(e.key==='Enter')void rename(c.id);if(e.key==='Escape')setEditing(null)}}/><button aria-label="ذخیره عنوان" disabled={historyBusy!==null||!editTitle.trim()} onClick={()=>void rename(c.id)}><Check size={15}/></button><button aria-label="لغو تغییر عنوان" onClick={()=>setEditing(null)}><X size={15}/></button></div>:<><a className="history-title" href={chatPath(c.id)} title={c.title} aria-label={c.title} onClick={event=>{if(event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;event.preventDefault();void openChat(c.id)}}>{c.pinned&&<span className="history-pin" title="سنجاق‌شده" aria-label="سنجاق‌شده"><Pin size={14}/></span>}<span>{c.title}</span></a><button className={'history-trigger '+(historyMenu===c.id?'active':'')} data-history-trigger={c.id} aria-label="گزینه‌های گفتگو" aria-haspopup="menu" aria-expanded={historyMenu===c.id} disabled={busy||historyBusy!==null} onClick={event=>showHistoryMenu(event,c)}><MoreHorizontal size={18}/></button></>}
   </div>)}</div>
   <div className="sidebar-bottom"><div className="privacy"><span><ShieldCheck size={21}/></span><div><b>کنترل کامل در دست توست</b><small>کلیدهای API فقط روی بک‌اند می‌مانند.</small></div></div><div className="profile"><div className="profile-avatar">V</div><div><b>VORNEX Workspace</b><small>Personal intelligence</small></div><span className="online-dot"/></div></div>
  </aside>
  {sidebar&&<button className="scrim" aria-label="بستن منوی کناری" onClick={()=>setSidebar(false)}/>}
  {historyMenuConversation&&<div ref={historyMenuRef} className="history-popover" role="menu" aria-label="گزینه‌های گفتگو" style={historyMenuPosition}><button role="menuitem" onClick={()=>{void copyText(window.location.origin+chatPath(historyMenuConversation.id),'chat-link-'+historyMenuConversation.id);setHistoryMenu(null)}}><span><Link2 size={16}/></span>کپی لینک گفتگو</button><button role="menuitem" disabled={historyBusy!==null} onClick={()=>void togglePin(historyMenuConversation)}><span><Pin size={16}/></span>{historyMenuConversation.pinned?'برداشتن سنجاق':'سنجاق گفتگو'}</button><button role="menuitem" onClick={()=>{setEditing(historyMenuConversation.id);setEditTitle(historyMenuConversation.title);setHistoryMenu(null)}}><span><Pencil size={16}/></span>تغییر نام</button><button role="menuitem" className="danger" onClick={()=>{deleteTriggerRef.current=document.querySelector<HTMLElement>(`[data-history-trigger="${historyMenuConversation.id}"]`);setDeleteTarget(historyMenuConversation);setHistoryMenu(null)}}><span><Trash2 size={16}/></span>حذف گفتگو</button></div>}
  <WebSearchPanel open={webSearchOpen} onClose={closeWebSearch} onUseUrl={url=>{setWorkspace('chat');setPrompt('این وب‌سایت را بررسی کن: '+url);setWebSearch('off');setWebSearchOpen(false);window.setTimeout(()=>document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus(),0)}}/>
  {deleteTarget&&<div className="help-backdrop" onMouseDown={event=>{if(event.target===event.currentTarget&&!historyBusy)setDeleteTarget(null)}}><section ref={deleteDialogRef} className="help-dialog delete-dialog" role="dialog" aria-modal="true" aria-labelledby="delete-conversation-title"><button className="help-close" aria-label="بستن" onClick={()=>setDeleteTarget(null)} disabled={historyBusy!==null}><X size={20}/></button><div className="help-mark"><Trash2 size={24}/></div><h2 id="delete-conversation-title">این گفت‌وگو حذف شود؟</h2><p>«{deleteTarget.title}» و تمام پیام‌های آن حذف می‌شوند. این کار قابل برگشت نیست.</p><div className="delete-actions"><button className="delete-cancel" onClick={()=>setDeleteTarget(null)} disabled={historyBusy!==null}>انصراف</button><button className="delete-confirm" onClick={()=>void remove(deleteTarget)} disabled={historyBusy!==null}>{historyBusy?'در حال حذف...':'حذف گفتگو'}</button></div></section></div>}
  {toast&&<div className={"spectra-toast "+toast.kind} role="status" aria-live="polite"><span>{toast.kind==='success'?<Check size={17}/>:toast.kind==='error'?<X size={17}/>:<CircleHelp size={17}/>}</span>{toast.message}<button onClick={()=>setToast(null)} aria-label="بستن"><X size={16}/></button></div>}
  {auditHistoryOpen&&<div className="help-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget&&!auditDeleteBusy)setAuditHistoryOpen(false)}}><section ref={auditDialogRef} className="help-dialog audit-history-dialog" role="dialog" aria-modal="true" aria-labelledby="audit-history-title"><button className="help-close" onClick={()=>setAuditHistoryOpen(false)} aria-label="بستن" disabled={auditDeleteBusy}><X size={20}/></button><div className="help-mark"><History size={24}/></div><h2 id="audit-history-title">گزارش‌های ذخیره‌شده سایت</h2><p>نتیجه بررسی لینک‌ها اینجا نگهداری می‌شود؛ لازم نیست برای بازبینی دوباره سایت را اسکن کنی.</p><div className="audit-history-refresh"><span>{auditHistoryTotal>0?`${auditHistoryTotal} گزارش ذخیره‌شده`:''}</span><button type="button" onClick={()=>void loadAuditHistory()} disabled={auditHistoryBusy||auditDeleteBusy}><RefreshCw size={15}/> {auditHistoryBusy?'در حال به‌روزرسانی…':'به‌روزرسانی فهرست'}</button></div>{auditError&&<div className="audit-history-error" role="alert"><span>{auditError}</span><button type="button" onClick={()=>void loadAuditHistory()} disabled={auditHistoryBusy||auditDeleteBusy}>تلاش دوباره</button></div>}{auditDeleteTarget&&<div className="audit-delete-confirm" role="alert"><div><Trash2 size={19}/><b>{auditDeleteTarget.all?'همه گزارش‌ها حذف شوند؟':auditDeleteTarget.ids.length===1?'این گزارش حذف شود؟':`${auditDeleteTarget.ids.length} گزارش حذف شوند؟`}</b></div><p>این کار قابل برگشت نیست و تصاویر وابسته نیز حذف می‌شوند.</p><div><button type="button" onClick={()=>setAuditDeleteTarget(null)} disabled={auditDeleteBusy}>انصراف</button><button type="button" className="danger" disabled={auditDeleteBusy} onClick={()=>void deleteSelectedAudits()}>{auditDeleteBusy?'در حال حذف…':'تأیید حذف'}</button></div></div>}{auditHistoryBusy?<p className="audit-history-loading" role="status"><History size={18}/> در حال بارگذاری گزارش‌ها…</p>:auditHistory.length?<><div className="audit-history-toolbar"><label><input type="checkbox" checked={selectedAuditIds.length===auditHistory.length&&auditHistory.length>0} onChange={e=>setSelectedAuditIds(e.target.checked?auditHistory.map(x=>x.id):[])} disabled={auditDeleteBusy}/> انتخاب همه در این صفحه</label><div><button disabled={!selectedAuditIds.length||auditDeleteBusy} onClick={()=>requestAuditDelete(selectedAuditIds)}><Trash2 size={15}/> حذف انتخاب‌شده‌ها ({selectedAuditIds.length})</button><button disabled={auditDeleteBusy} onClick={()=>requestAuditDelete([],true)}><Trash2 size={15}/> حذف همه {auditHistoryTotal>0?`(${auditHistoryTotal})`:''}</button></div></div><div className="audit-history-list">{auditHistory.map(item=><article key={item.id}><label className="audit-select"><input type="checkbox" aria-label={'انتخاب '+(item.page_title||item.submitted_url||item.id)} checked={selectedAuditIds.includes(item.id)} onChange={()=>toggleAuditSelection(item.id)} disabled={auditDeleteBusy}/></label><div><b>{item.page_title||item.final_url||item.submitted_url}</b><small dir="ltr">{item.final_url||item.submitted_url}</small><small><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString('fa-IR')}</time> · HTTP {item.http_status??'-'}{item.status==='failed'?' · ناموفق':item.status==='cancelled'?' · متوقف‌شده':item.status==='running'?' · در حال بررسی':''}</small></div><div className="audit-row-actions"><button onClick={()=>void reopenAudit(item.id)} disabled={item.status!=='completed'||auditDeleteBusy}><FolderOpen size={16}/> باز کردن</button><button type="button" className="audit-row-delete" aria-label={'حذف گزارش '+(item.page_title||item.submitted_url||item.id)} title="حذف این گزارش" onClick={()=>requestAuditDelete([item.id])} disabled={auditDeleteBusy}><Trash2 size={17}/></button></div></article>)}</div></>:!auditError?<p className="audit-history-empty"><FolderOpen size={22}/> گزارشی ذخیره نشده است.</p>:null}<button className="help-primary" onClick={()=>setAuditHistoryOpen(false)} disabled={auditDeleteBusy}>بستن</button></section></div>}
  {helpOpen&&<div className="help-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setHelpOpen(false)}}><section className="help-dialog" role="dialog" aria-modal="true" aria-labelledby="workspace-help-title"><button className="help-close" onClick={()=>setHelpOpen(false)} aria-label="بستن"><X size={20}/></button><div className="help-mark"><CircleHelp size={24}/></div><h2 id="workspace-help-title">{workspace==='chat'?'راهنمای دستیار هوشمند':workspace==='prospects'?'راهنمای مشتریان بالقوه':'راهنمای حافظه راهبردی و تحلیل نتایج'}</h2>{workspace==='chat'?<><p>این بخش نقطه شروع کار توست. لازم نیست همه ابزارهای دیگر را دستی مدیریت کنی.</p><ul><li><b>لینک سایت:</b> آدرس را وارد کن و از گزینه «تحلیل سایت» برای بررسی واقعی صفحات و شواهد استفاده کن.</li><li><b>تصویر و فایل:</b> اسکرین‌شات، PDF یا سند را پیوست کن؛ برای ساخت خروجی، «یک PDF بساز: ...» بنویس یا از بخش «تولید تصویر» یک مدل تصویری انتخاب کن.</li><li><b>تحلیل:</b> از دستیار بخواه یافته‌ها را اولویت‌بندی کند، اثر تجاری را توضیح دهد و قدم بعدی را پیشنهاد کند.</li><li><b>جست‌وجوی وب:</b> برای خبر و اطلاعات تازه، از دکمه بالای صفحه یا حالت وب در پایین گفتگو استفاده کن؛ منابع با لینک نمایش داده می‌شوند.</li><li><b>تغییر مدل:</b> تاریخچه و فایل‌های همین گفتگو حفظ می‌شوند؛ مدل‌های Gemini، OpenAI و Grok قابل انتخاب‌اند و از کلید ارائه‌دهنده در سرور استفاده می‌کنند.</li><li><b>لینک گفتگو:</b> هر گفتگو آدرس مخصوص خود را دارد؛ می‌توانی همان آدرس را در تب‌های دیگر باز کنی یا از منوی گفتگو کپی کنی.</li><li><b>Think:</b> برای بررسی عمیق‌تر، این حالت را روشن کن؛ فقط نتیجه و دلایل قابل بررسی نمایش داده می‌شود، نه فرآیند خصوصی فکر کردن.</li><li><b>محدودیت:</b> نتیجه باید به شواهد متصل باشد؛ تصمیم و ارسال پیام خارجی با تأیید توست.</li></ul></>:workspace==='prospects'?<><p>این قسمت دفترچه پرونده شرکت‌هایی است که احتمال دارد به مشتری VORNEX تبدیل شوند.</p><ul><li><b>پرونده:</b> نام شرکت و وب‌سایت را ثبت کن؛ در صورت داشتن لینک، تحلیل سایت را اجرا کن.</li><li><b>شواهد:</b> اطلاعات از سایت یا منبع عمومی را با URL ثبت کن؛ ادعاهای بدون منبع قابل اتکا نیستند.</li><li><b>یافته‌ها:</b> مشکلات فنی مشاهده‌شده و اثر احتمالی آن‌ها بر کسب‌وکار را نگه دار.</li><li><b>هوش شرکت:</b> استخراج اطلاعات از شواهد انتخاب‌شده، پیشنهاد اولیه می‌سازد؛ قبل از پذیرش بررسی کن.</li><li><b>ارتباط و نتیجه:</b> پیش‌نویس پیام، تعامل‌ها و نتیجه واقعی را ثبت کن. هیچ پیامی خودکار ارسال نمی‌شود.</li></ul></>:<><p>این بخش قرار است به‌مرور تجربه جذب مشتری را ثبت کند؛ لازم نیست برای هر کار روزمره چیزی وارد کنی.</p><ul><li><b>پروفایل VORNEX:</b> خدمات و مهارت‌های واقعی را مشخص می‌کند تا دستیار چیزی را به‌اشتباه به تو نسبت ندهد.</li><li><b>حافظه راهبردی:</b> فقط درس‌هایی را ثبت کن که از تجربه واقعی جذب مشتری به دست آمده‌اند؛ مثلاً کدام منبع لید باکیفیت‌تری داشته است.</li><li><b>تحلیل نتایج:</b> آمار قراردادهای برده/باخته و پاسخ‌ها را از داده‌های ثبت‌شده جمع می‌کند؛ علت موفقیت را بدون شواهد اثبات نمی‌کند.</li><li><b>اگر هنوز داده نداری:</b> این قسمت را خالی بگذار؛ برای استفاده از دستیار لازم نیست فعلاً دستی آن را پر کنی.</li></ul></>}<button className="help-primary" onClick={()=>setHelpOpen(false)}>متوجه شدم</button></section></div>}
  <main className="main-panel">
   <header className="topbar"><button className="menu-button" aria-label="باز کردن منوی کناری" onClick={()=>setSidebar(true)}><Menu size={21}/></button><div className="breadcrumbs"><span>Workspace</span><i>/</i><b>{workspace==='chat'?'دستیار هوشمند':workspace==='prospects'?'مشتریان بالقوه':'حافظه راهبردی و تحلیل نتایج'}</b></div><button className="workspace-help" onClick={()=>setHelpOpen(true)} aria-label="راهنمای این بخش" title="راهنمای این بخش"><CircleHelp size={18}/></button><button className="web-search-button" onClick={()=>setWebSearchOpen(true)}><span><Search size={17}/></span> جست‌وجوی وب</button><button className="audit-history-button" onClick={()=>void openAuditHistory()}><FolderOpen size={17}/> گزارش‌ها</button><div className="top-status"><span className="status-dot"/> نشست امن <div className="user-avatar">{authUser?.slice(0,1).toUpperCase()||'V'}</div><button className="logout-button" onClick={()=>void signOut()}><LogOut size={15}/> خروج</button></div></header>
   {workspace==='prospects'?<div className="workspace-scroll"><Prospects/></div>:workspace==='strategy'?<div className="workspace-scroll"><Strategy/></div>:<section className={'chat-scroll ' + (aiReviewBusy ? 'audit-active' : '')}>
    {aiReviewBusy && auditProgress && <AuditProgressCard progress={auditProgress}/>}
    {messages.length===0?<div className="welcome">
     <div className="welcome-hero"><div className="welcome-copy"><div className="eyebrow"><span/> VORNEX / BUSINESS INTELLIGENCE <span/></div><h1>از وب‌سایت تا <em>فرصت تجاری</em></h1><p className="welcome-description">SPECTRA اطلاعات عمومی، ساختار وب‌سایت و نشانه‌های فنی را بررسی می‌کند تا فرصت‌های واقعی همکاری را پیدا کنی؛ همراه با شواهد، اولویت و اقدام پیشنهادی.</p><div className="welcome-caption"><span/> دستیار خصوصی برای تصمیم‌های بهتر</div></div><div className="welcome-visual" aria-hidden="true"><div className="welcome-orb"><i/><i/><i/><span><Sparkles size={34}/></span></div><span className="welcome-visual-caption">SPECTRA / SIGNAL TO ACTION</span></div></div><form className="welcome-url-tool" onSubmit={e=>{e.preventDefault();if(aiReviewBusy)stop();else void analyzeLink(quickUrl.trim())}}>
      <div className="welcome-url-copy"><b><Globe2 size={18}/> تحلیل یک وب‌سایت را شروع کن</b><span>لینک سایت را وارد کن؛ SPECTRA صفحات عمومی را بررسی می‌کند و فرصت‌های مستند را گزارش می‌دهد.</span></div>
      <div className="welcome-url-input"><input dir="ltr" type="text" inputMode="url" aria-label="آدرس وب‌سایت" placeholder="https://company.com" value={quickUrl} onChange={e=>setQuickUrl(e.target.value)}/><button type="submit" disabled={busy||(!aiReviewBusy&&!websiteUrl(quickUrl))}>{aiReviewBusy?'توقف بررسی':'شروع تحلیل سایت'}{aiReviewBusy?<StopIcon/>:<ArrowLeft size={15}/>}</button></div></form>
     <div className="capabilities"><span><Search size={15}/> تحقیق و تحلیل</span><i/><span><ShieldCheck size={15}/> مبتنی بر شواهد</span><i/><span><Sparkles size={15}/> چندرسانه‌ای</span></div>
     <div className="starter-heading"><span>از کجا شروع کنیم؟</span><small>ابزارهای آماده برای شروع کار</small></div><div className="starter-grid">{starter.map(({icon:Icon,title,description},index)=><button key={title} className={title==='جست‌وجوی وب'?'starter-search':''} onClick={()=>{if(title==='جست‌وجوی وب'){setWebSearch('on');setWebSearchOpen(true)}else if(title==='تولید تصویر'){enterImageMode()}else applyStarter(description)}}><span className="starter-icon"><Icon size={20}/></span><span className="starter-copy"><b>{title}</b><small>{description}</small></span><i><span className="starter-index">0{index+1}</span><ChevronLeft size={19}/></i></button>)}</div><div className="welcome-secondary-actions"><button type="button" className="welcome-secondary" onClick={()=>applyStarter('یک PDF بساز: ')}><FileText size={14}/> ساخت PDF</button><button type="button" className="welcome-secondary" onClick={()=>fileRef.current?.click()}><Paperclip size={14}/> افزودن فایل</button><button type="button" className="welcome-secondary" onClick={()=>applyStarter('یک پیام حرفه‌ای لینکدین بر اساس اطلاعات واقعی مخاطب بنویس.')}><MessageSquare size={14}/> پیام لینکدین</button></div>
    </div>:<div className="conversation"><div className="conversation-title"><span><MessageSquare size={17}/> گفتگوی جاری <i><Sparkles size={14}/></i></span><div className="conversation-tools"><small>{messages.length} پیام · حافظه فقط همین گفتگو</small>{current&&<button type="button" aria-label="کپی لینک گفتگو" title="کپی لینک گفتگو" onClick={()=>void copyText(window.location.origin+chatPath(current),'current-chat-link')}>{copiedAction==='current-chat-link'?<Check size={15}/>:<Link2 size={15}/>}</button>}</div></div>{messages.map(m=><article className={'message '+m.role} key={m.id}><div className="message-avatar" aria-hidden="true">{m.role==='assistant'?<Sparkles size={18}/>: (authUser?.slice(0,1).toUpperCase()||'V')}</div><div className="message-content"><div className="message-label"><b>{m.role==='assistant'?'SPECTRA':'شما'}</b>{m.role==='assistant'&&<small>{m.model?modelName(m.model,[...models,...imageModels]):m.provider==='local'?'ابزار محلی SPECTRA':'مدل نامشخص'}</small>}{m.role==='assistant'&&m.thinking_mode&&<span className="thinking-badge"><BrainCircuit size={13}/> Think</span>}{m.created_at&&<time dateTime={m.created_at}>{formatMessageTime(m.created_at)}</time>}</div><Suspense fallback={<div className="markdown-loading">در حال آماده‌سازی نمایش متن...</div>}><ChatMarkdown text={m.text} copyText={copyText} copiedAction={copiedAction}/></Suspense>{m.role==='assistant'&&m.sources&&m.sources.length>0&&<details className="message-sources"><summary><span><Globe2 size={16}/> منابع وب <small>{m.sources.length}</small></span><ChevronDown size={17}/></summary><ul>{m.sources.filter(source=>safeSourceUrl(source.url)).map(source=><li key={source.url}><a href={safeSourceUrl(source.url)} target="_blank" rel="noopener noreferrer"><b>{source.title}</b><small dir="ltr">{sourceHost(source.url)} <ArrowUpRight size={13}/></small></a><span className="source-evidence">{source.authority==='official'?'منبع رسمی · ':''}{sourceEvidenceLabel(source)}</span></li>)}</ul></details>}{m.role==='assistant'&&m.search_info?.state==='unavailable'&&<p className="search-unavailable">جست‌وجوی زنده در دسترس نبود؛ این پاسخ بر منابع زنده تأیید نشده است.</p>}{m.role==='assistant'&&m.search_info?.state==='no_results'&&<p className="search-unavailable">جست‌وجو انجام شد، اما منبع مرتبطی پیدا نشد؛ اطلاعات تازه تأیید نشده‌اند.</p>}{m.role==='assistant'&&m.text&&<div className="message-actions"><button type="button" onClick={()=>void copyText(m.text,m.id)}>{copiedAction===m.id?<Check size={14}/>:<Copy size={14}/>} {copiedAction===m.id?'کپی شد':'کپی پاسخ'}</button></div>}{m.file_items?.length?m.file_items.map(file=><button type="button" className="message-file" key={file.id} onClick={()=>void downloadFile(file)}><FileText size={15}/><span>{file.name}</span><Download size={14}/></button>):m.files?.map(f=><div className="message-file" key={f}><FileText size={15}/> {f}</div>)}{m.artifacts?.map(file=><div className="message-artifact" key={file.id}><span className="artifact-icon">{file.kind==='image'?<Image size={21}/>:<FileText size={21}/>}</span><div><b>{file.name}</b><small>{file.kind==='image'?'تصویر':'PDF'} · {Math.max(1,Math.ceil(file.size/1024))} KB{file.source==='local'?' · ابزار محلی':''}</small></div><button type="button" onClick={()=>void downloadFile(file)}><Download size={16}/> دانلود</button></div>)}</div></article>)}{busy&&(messages[messages.length-1]?.role==='user'||!messages[messages.length-1]?.text)&&<article className="message assistant"><div className="message-avatar"><Sparkles size={18}/></div><div className="message-content"><div className="message-label">SPECTRA</div><div className="typing"><i/><i/><i/><span>{webSearch==='on'||messages[messages.length-1]?.search_info?.state==='searching'?'در حال جست‌وجو و آماده‌سازی پاسخ':thinking?'در حال بررسی عمیق‌تر و آماده‌سازی پاسخ':'در حال تحلیل و آماده‌سازی پاسخ'}</span></div></div></article>}<div ref={bottomRef}/></div>}
   </section>}
   {workspace==='chat'&&<footer className="composer-area">
    {error&&<div className="error-box">{error}</div>}
    {files.length>0&&<div className="file-queue">{files.map((f,i)=><div key={f.name+i}><FileText size={15}/> {f.name}<button aria-label={'حذف '+f.name} onClick={()=>setFiles(v=>v.filter((_,n)=>n!==i))}><X size={14}/></button></div>)}</div>}
    <div className="composer-tools"><ModelPicker open={modelOpen} busy={busy||aiReviewBusy} model={model} models={models} imageModels={imageModels} section={modelProvider} loading={modelLoading} catalogueError={modelCatalogueError} providers={providerStatuses} menuRef={modelMenuRef} onToggle={()=>{if(!modelOpen&&model)setModelProvider(sectionForModel(model));setModelOpen(value=>!value)}} onClose={()=>setModelOpen(false)} onSection={setModelProvider} onChoose={chooseModel} onRetry={()=>void loadModels()}/><div className="composer-options"><button type="button" className={'image-mode-toggle '+(imageMode?'active':'')} aria-pressed={imageMode} onClick={()=>{if(imageMode)exitImageMode();else enterImageMode()}}><Image size={16}/> تولید تصویر</button><button type="button" className={'web-toggle '+webSearch} aria-pressed={webSearch==='on'} title="خودکار: برای اخبار و پرسش‌های تازه؛ روشن: جست‌وجوی اجباری؛ خاموش: بدون جست‌وجو" onClick={()=>setWebSearch(value=>value==='auto'?'on':value==='on'?'off':'auto')}><span><Globe2 size={15}/></span>{webSearch==='on'?'وب روشن':webSearch==='off'?'وب خاموش':'وب: خودکار'}</button><button type="button" className={'think-toggle '+(thinking?'active':'')} aria-pressed={thinking} aria-label="حالت Think" title={thinkingAvailable?'Think: بررسی عمیق‌تر و استدلال قابل بررسی؛ فکر خصوصی نمایش داده نمی‌شود.':'این مدل از حالت Think پشتیبانی نمی‌کند.'} disabled={busy||aiReviewBusy||!thinkingAvailable} onClick={()=>setThinking(value=>!value)}><BrainCircuit size={16}/><span>Think</span>{thinking&&<i/>}</button><span className="model-hint">{imageMode?'تولید تصویر با مدل انتخاب‌شده':'حافظه فقط همین گفتگو'}</span></div></div>
    {detectedUrl&&!aiReviewBusy&&!auditProgress&&<div className="link-analysis-action"><span><Link2 size={15}/> لینک سایت شناسایی شد</span><button type="button" onClick={()=>void analyzeLink()} disabled={aiReviewBusy||busy}><Sparkles size={15}/>{aiReviewBusy?'در حال بررسی و تحلیل...':'تحلیل کامل سایت'}</button></div>}<form className="composer" onSubmit={send}><input ref={fileRef} type="file" multiple accept="image/png,image/jpeg,image/webp,application/pdf,.docx,.xlsx,.txt,.md,.csv,.json,.log,.yaml,.yml,.xml,.html,.css,.js,.ts,.py,.sql" hidden onChange={addFiles}/>{!imageMode&&<button type="button" className="attach-button" aria-label="افزودن فایل" title="افزودن فایل" onClick={()=>fileRef.current?.click()}><Paperclip size={20}/></button>}<textarea dir="auto" aria-label={imageMode?'توضیح تصویر':'پیام به SPECTRA'} value={prompt} onChange={e=>setPrompt(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();void send()}}} placeholder={imageMode?'تصویری را که می‌خواهی بسازی توصیف کن...':'پیام خود را بنویسید یا فایل و تصویر پیوست کنید...'} rows={1}/><button className={'send-button ' + (busy||aiReviewBusy?'is-stop':'')} type="submit" aria-label={busy||aiReviewBusy?'توقف':imageMode?'تولید تصویر':'ارسال پیام'} title={busy||aiReviewBusy?'توقف':imageMode?'تولید تصویر':'ارسال پیام'} disabled={!busy&&!aiReviewBusy&&((modelLoading&&!localArtifact&&!detectedUrl)||(!modelAvailable&&!localArtifact&&!detectedUrl)||(!prompt.trim()&&(imageMode||!files.length)))}>{busy||aiReviewBusy?<StopIcon/>:<SendIcon/>}</button></form>
    <div className="composer-foot"><span>Enter برای ارسال · Shift + Enter برای خط جدید</span><span>پاسخ‌های هوش مصنوعی را در موارد مهم بررسی کن.</span></div>
   </footer>}
  </main>
 </div>
}
export default App
