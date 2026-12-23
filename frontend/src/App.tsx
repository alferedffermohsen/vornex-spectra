import { useCallback, useEffect, useRef, useState, lazy, Suspense, type FormEvent, type ChangeEvent } from 'react'
import { apiFetch } from './api'
import { notify, type ToastKind } from './ui'
import './App.css'
import Prospects from './Prospects'
import Strategy from './Strategy'
import './Redesign.css'
import './Identity.css'
import './FinalPolish.css'
import { buildAuditMarkdown } from './auditReport'

type Message = { id: string; role: 'user' | 'assistant'; text: string; files?: string[]; model?: string }
type Model = { id: string; name: string; provider: string; group: 'recommended' | 'reasoning' | 'fast' | 'general'; capability?: string; available?: boolean; verification_status?: string }
type Conversation = { id: string; title: string; model: string; pinned?: boolean }
type AuditHistoryItem = { id: string; page_title?: string; final_url?: string; submitted_url?: string; created_at: string; http_status?: number | null; status: string }
type AuditProgress = { percent: number; message: string; stage: string; pages_completed?: number; pages_total?: number; current_url?: string }

const ChatMarkdown = lazy(() => import('./ChatMarkdown'))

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
  ai_rate_limited: 'محدودیت موقت درخواست‌های Gemini فعال شده؛ کمی بعد دوباره تلاش کن.',
  ai_provider_error: 'سرویس هوش مصنوعی فعلاً پاسخ‌گو نیست؛ بررسی فنی انجام شده، اما تحلیل هوشمند کامل نشد.',
  ai_provider_not_configured: 'کلید API هوش مصنوعی تنظیم نشده.',
} as Record<string, string>)[code || ''] || code || fallback

const modelGroups = [
  { id: 'recommended', label: 'پیشنهادی' },
  { id: 'reasoning', label: 'استدلالی' },
  { id: 'fast', label: 'سریع' },
  { id: 'general', label: 'عمومی' },
]

const starter: [string, string, string][] = [
  ['⌕', 'تحلیل وب‌سایت', 'بررسی فرصت‌های تجاری، تجربه کاربری و ایرادهای فنی'],
  ['◎', 'ارزیابی مشتری بالقوه', 'شناخت شرکت و سنجش تناسب آن با خدمات VORNEX'],
  ['↗', 'پیام اختصاصی لینکدین', 'نوشتن پیام حرفه‌ای بر اساس اطلاعات واقعی مخاطب'],
  ['⌁', 'تحلیل فایل و تصویر', 'بررسی دقیق فایل‌ها، تصاویر و اسناد پیوست'],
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
  const [models, setModels] = useState<Model[]>([])
  const [model, setModel] = useState('gemini-3.8-flash')
  const [modelGroup, setModelGroup] = useState('recommended')
  const [modelProvider, setModelProvider] = useState<'gemini' | 'openai'>('gemini')
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [current, setCurrent] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [modelOpen, setModelOpen] = useState(false)
  const [sidebar, setSidebar] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [copiedAction, setCopiedAction] = useState<string | null>(null)
  const [toast, setToast] = useState<{ message: string; kind: ToastKind } | null>(null)
  const [helpOpen, setHelpOpen] = useState(false)
  const [aiReviewBusy, setAiReviewBusy] = useState(false)
  const [auditProgress, setAuditProgress] = useState<AuditProgress | null>(null)
  const [auditHistoryOpen, setAuditHistoryOpen] = useState(false)
  const [auditHistory, setAuditHistory] = useState<AuditHistoryItem[]>([])
  const [auditHistoryBusy, setAuditHistoryBusy] = useState(false)
  const [selectedAuditIds, setSelectedAuditIds] = useState<string[]>([])
  const [auditDeleteBusy, setAuditDeleteBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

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
      setAuthUser(null)
      setWorkspace('chat')
      setMessages([])
      setCurrent(null)
      setConversations([])
      notify('از حساب کاربری خارج شدی.', 'success')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خروج از حساب ناموفق بود.')
    }
  }

  const refresh = useCallback(() => apiFetch('/api/ai/conversations/')
    .then(response => response.ok ? response.json() : null)
    .then(data => data?.items && setConversations(data.items))
    .catch(() => {}), [])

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

  useEffect(() => { void checkSession() }, [])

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

  useEffect(() => {
    if (!authUser) return
    apiFetch('/api/ai/models/')
      .then(response => response.ok ? response.json() : null)
      .then(data => {
        if (Array.isArray(data?.models)) {
          setModels(data.models)
          const nextDefault = data.default_model || data.models[0]?.id || ''
          setModel(nextDefault)
          const selected = data.models.find((item: Model) => item.id === nextDefault)
          setModelProvider(selected?.provider === 'openai' ? 'openai' : 'gemini')
        }
      })
      .catch(() => {})
    refresh()
  }, [authUser, refresh])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, busy])

  const newChat = () => {
    setWorkspace('chat')
    setMessages([])
    setCurrent(null)
    setError('')
    setFiles([])
    setModelOpen(false)
    setSidebar(false)
  }

  const openChat = async (id: string) => {
    setModelOpen(false)
    setError('')
    try {
      const response = await apiFetch('/api/ai/conversations/' + id + '/')
      const data = await readApiJson(response)
      if (!response.ok) throw new Error('گفت‌وگو بارگذاری نشد.')
      setCurrent(data.id)
      setMessages(data.messages)
      setModel(data.model || 'gemini-3.8-flash');setModelProvider(data.provider || (models.find(item=>item.id===data.model)?.provider as 'gemini'|'openai') || 'gemini')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'بارگذاری گفت‌وگو ناموفق بود.')
    }
  }

  const rename = async (id: string) => {
    if (!editTitle.trim()) return
    try {
      const response = await apiFetch('/api/ai/conversations/' + id + '/', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: editTitle.trim() }),
      })
      if (!response.ok) throw new Error('تغییر عنوان گفت‌وگو انجام نشد.')
      setEditing(null)
      refresh()
      notify('عنوان گفت‌وگو به‌روزرسانی شد.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'تغییر عنوان ناموفق بود.')
    }
  }

  const togglePin = async (conversation: Conversation) => {
    try {
      const response = await apiFetch('/api/ai/conversations/' + conversation.id + '/', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pinned: !conversation.pinned }),
      })
      if (!response.ok) throw new Error('تغییر وضعیت سنجاق گفتگو انجام نشد.')
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'خطا در سنجاق گفتگو.')
    }
  }

  const remove = async (id: string) => {
    if (!window.confirm('این گفت‌وگو و پیام‌های آن حذف شود؟')) return
    try {
      const response = await apiFetch('/api/ai/conversations/' + id + '/', { method: 'DELETE' })
      if (!response.ok) throw new Error('حذف گفت‌وگو انجام نشد.')
      if (current === id) newChat()
      refresh()
      notify('گفت‌وگو حذف شد.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'حذف گفت‌وگو ناموفق بود.')
    }
  }

  const addFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files || [])
    const accepted = selected.filter(file => file.size <= 12 * 1024 * 1024)
    if (accepted.length !== selected.length) setError('فایل‌های بزرگ‌تر از ۱۲ مگابایت پذیرفته نمی‌شوند.')
    setFiles(value => value.concat(accepted).slice(0, 5))
    event.target.value = ''
  }

  const send = async (event?: FormEvent<HTMLFormElement>) => {
    event?.preventDefault()
    if (busy || (!prompt.trim() && !files.length)) return
    if (!models.some(item => item.id === model && item.available !== false)) {
      setError('مدل انتخاب‌شده در حال حاضر در دسترس نیست.')
      return
    }
    const text = prompt.trim() || 'فایل‌های پیوست‌شده را تحلیل کن.'
    const selectedFiles = [...files]
    setMessages(value => [...value, {
      id: crypto.randomUUID(), role: 'user', text,
      files: selectedFiles.map(file => file.name),
    }])
    setPrompt('')
    setFiles([])
    setError('')
    setBusy(true)

    const form = new FormData()
    form.append('prompt', text)
    form.append('model', model)
    form.append('stream', '1')
    if (current) form.append('conversation_id', current)
    selectedFiles.forEach(file => form.append('files', file))
    const streamId = crypto.randomUUID()

    try {
      const response = await apiFetch('/api/ai/chat/stream/', { method: 'POST', body: form })
      const contentType = response.headers.get('content-type') || ''
      if (!response.ok) {
        let message = 'درخواست ناموفق بود.'
        try {
          const data = await readApiJson(response)
          message = data.detail || data.error || message
        } catch {}
        throw new Error(message)
      }

      if (contentType.includes('text/event-stream') && response.body) {
        setMessages(value => [...value, { id: streamId, role: 'assistant', text: '', model }])
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        let streamed = ''
        let completed = false
        const consume = (frame: string) => {
          const line = frame.split('\n').find(item => item.startsWith('data:'))
          if (!line) return
          const eventData = JSON.parse(line.slice(5).trim())
          if (eventData.type === 'delta') {
            streamed += eventData.text || ''
            setMessages(value => value.map(message => message.id === streamId ? { ...message, text: streamed } : message))
          } else if (eventData.type === 'done') {
            completed = true
            setCurrent(eventData.conversation_id)
            setModel(eventData.model || model)
            refresh()
          } else if (eventData.type === 'error') {
            if (eventData.conversation_id) {
              setCurrent(eventData.conversation_id)
              refresh()
            }
            throw new Error(eventData.message || 'پاسخ هوش مصنوعی با خطا متوقف شد.')
          }
        }

        while (true) {
          const { value, done } = await reader.read()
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
        setCurrent(data.conversation_id)
        setModel(data.model || model)
        setMessages(value => [...value, { id: streamId, role: 'assistant', text: data.text, model: data.model }])
        refresh()
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'ارسال پیام با خطا مواجه شد.')
      setMessages(value => value.filter(message => message.id !== streamId || message.text))
      void apiFetch('/api/ai/models/')
        .then(response => response.ok ? readApiJson(response) : null)
        .then(data => {
          if (Array.isArray(data?.models)) {
            setModels(data.models)
            setModel(current => {
              if (data.models.some((item: Model) => item.id === current && item.available !== false)) return current
              const fallback = data.default_model || data.models[0]?.id || ''
              const selected = data.models.find((item: Model) => item.id === fallback)
              if (selected?.provider === 'gemini' || selected?.provider === 'openai') setModelProvider(selected.provider)
              return fallback
            })
          }
        })
        .catch(() => {})
    } finally {
      setBusy(false)
    }
  }

 const detectedUrl=prompt.match(/https?:\/\/[^\s]+/i)?.[0]?.replace(/[),.;!?]+$/,'')
 const analyzeLink=async(urlOverride?:string)=>{
  const targetUrl=urlOverride||detectedUrl
  if(!targetUrl||aiReviewBusy||busy)return
  setAiReviewBusy(true);setAuditProgress({percent:1,stage:'queued',message:'در حال آماده‌سازی بررسی سایت'});setError('')
  try{
   const auditResponse=await apiFetch('/api/audits/crawl/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:targetUrl,max_pages:250,model})})
   let audit=await readApiJson(auditResponse)
   if(!auditResponse.ok)throw Error(audit?.error?.message||audit?.error||'بررسی فنی سایت آغاز نشد.')
   const auditId=audit.id
   if(!auditId)throw Error('شناسه بررسی از سرور دریافت نشد.')
   const startedAt=Date.now()
   while(audit.status==='running'){
    const progress=audit.progress||{}
    setAuditProgress({
     percent:Math.max(1,Math.min(86,Number(progress.percent)||1)),
     stage:progress.stage||'crawling',
     message:progress.message||'در حال بررسی صفحات سایت',
     pages_completed:progress.pages_completed,
     pages_total:progress.pages_total,
     current_url:progress.current_url,
    })
    if(Date.now()-startedAt>15*60*1000)throw Error('بررسی بیش از ۱۵ دقیقه طول کشید؛ وضعیت گزارش را از بخش گزارش‌ها بررسی کن.')
    await new Promise(resolve=>window.setTimeout(resolve,1800))
    const statusResponse=await apiFetch('/api/audits/'+auditId+'/')
    audit=await readApiJson(statusResponse)
    if(!statusResponse.ok)throw Error(audit?.error?.message||audit?.error||'دریافت وضعیت بررسی ناموفق بود.')
   }
   if(audit.status!=='completed')throw Error(audit.progress?.message||'خزش سایت کامل نشد؛ گزارش در تاریخچه با وضعیت خطا ثبت شده است.')
   const pageCount=audit.result?.crawl?.pages_inspected||audit.progress?.pages_completed||0
   setAuditProgress({percent:88,stage:'ai_analysis',message:`${pageCount} صفحه بررسی شد؛ در حال تحلیل کیفیت سایت، تجربه کاربری و شواهد فنی`,pages_completed:pageCount,pages_total:audit.result?.crawl?.max_pages||250})
   const analysisResponse=await apiFetch('/api/audits/'+auditId+'/analyze/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({model})})
   let report=await readApiJson(analysisResponse)
   if(!analysisResponse.ok){
    report={
     executive_summary:'خزش فنی سایت با موفقیت انجام شد، اما سرویس تحلیل هوشمند در دسترس نبود. یافته‌های فنی مستند و شواهد خام در گزارش حفظ شده‌اند.',
     opportunities:[],
     limitations:[apiErrorMessage(report.error,'تحلیل هوشمند در این نوبت در دسترس نبود.'),'جمع‌بندی هوشمند و بررسی بصری تولید نشد؛ گزارش فنی بر اساس مشاهدات خودکار ارائه شده است.'],
     next_step:'پس از رفع دسترسی ارائه‌دهنده هوش مصنوعی، تحلیل هوشمند همین گزارش را دوباره اجرا کن.'
    }
   }
   setAuditProgress({percent:96,stage:'saving',message:'گزارش آماده شد؛ در حال ذخیره نتیجه تحلیل',pages_completed:pageCount,pages_total:audit.result?.crawl?.max_pages||250})
   const lines=buildAuditMarkdown(audit,report)
   const saved=await apiFetch('/api/ai/conversations/from-audit/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({audit_id:auditId,summary:lines,model:report.model||model})})
   const chat=await readApiJson(saved)
   if(!saved.ok)throw Error(apiErrorMessage(chat.error, 'ذخیره‌سازی گفتگو موفق نشد.'))
   setAuditProgress({percent:100,stage:'completed',message:'بررسی و تحلیل کامل شد',pages_completed:pageCount,pages_total:audit.result?.crawl?.max_pages||250})
   await new Promise(resolve=>window.setTimeout(resolve,650))
   setCurrent(chat.conversation_id);setModel(chat.model||report.model||model);setMessages(chat.messages||[]);setWorkspace('chat');refresh();setPrompt('');setQuickUrl('');notify('تحلیل ذخیره شد و به گفتگوی اختصاصی متصل شد.','success')
  }catch(e){setError(e instanceof Error && (e.message.includes('robots.txt') || e.message.includes('robots_disallowed')) ? 'این وب‌سایت در robots.txt دسترسی ربات‌های خودکار به این صفحه را مسدود کرده است؛ SPECTRA نمی‌تواند بدون اجازهٔ سایت آن را بخزد. برای تحلیل کامل، دسترسی خزنده را از مدیر سایت درخواست کن.' : e instanceof Error ? e.message:'تحلیل لینک ناموفق بود.')}
  finally{setAiReviewBusy(false);setAuditProgress(null)}
 }
 const openAuditHistory=async()=>{setSelectedAuditIds([]);setAuditHistoryBusy(true);setAuditHistoryOpen(true);try{const r=await apiFetch('/api/audits/');const d=await readApiJson(r);if(!r.ok)throw Error(d.error||'دریافت گزارش‌ها ناموفق بود.');setAuditHistory(d.items||[])}catch(e){setError(e instanceof Error?e.message:'دریافت گزارش‌ها ناموفق بود.')}finally{setAuditHistoryBusy(false)}}
 const toggleAuditSelection=(id:string)=>setSelectedAuditIds(v=>v.includes(id)?v.filter(x=>x!==id):[...v,id])
 const deleteSelectedAudits=async(all=false)=>{if(auditDeleteBusy)return;const count=all?auditHistory.length:selectedAuditIds.length;if(!count)return;if(!window.confirm((all?'تمام ':'')+count+' گزارش انتخاب‌شده حذف شوند؟ این کار برگشت‌پذیر نیست.'))return;setAuditDeleteBusy(true);try{const r=await apiFetch('/api/audits/',{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify(all?{all:true}:{ids:selectedAuditIds})});const d=await readApiJson(r);if(!r.ok)throw Error(d.error||'حذف گزارش‌ها ناموفق بود.');setAuditHistory(v=>all?[]:v.filter(x=>!selectedAuditIds.includes(x.id)));setSelectedAuditIds([]);notify((d.deleted||0)+' گزارش حذف شد.','success')}catch(err){setError(err instanceof Error?err.message:'حذف گزارش‌ها ناموفق بود.')}finally{setAuditDeleteBusy(false)}}
 const reopenAudit=async(id:string)=>{try{const r=await apiFetch('/api/audits/'+id+'/');const d=await readApiJson(r);if(!r.ok)throw Error(d.error||'بازکردن گزارش ناموفق بود.');const result=d.result||{},ai=result.ai_analysis;if(result.conversation_id){await openChat(result.conversation_id)}else{const lines=buildAuditMarkdown(d,ai||{});const saved=await apiFetch('/api/ai/conversations/from-audit/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({audit_id:id,summary:lines,model:ai?.model||model})});const chat=await readApiJson(saved);if(!saved.ok)throw Error(chat.error||'ذخیره گفتگو ناموفق بود.');setCurrent(chat.conversation_id);setModel(chat.model||ai?.model||model);setMessages(chat.messages||[]);refresh()}setWorkspace('chat');setAuditHistoryOpen(false)}catch(e){setError(e instanceof Error?e.message:'بازکردن گزارش ناموفق بود.')}}
 const applyStarter=(text:string)=>{setPrompt(text);document.querySelector<HTMLTextAreaElement>('.composer textarea')?.focus()}
 const providerModels=models.filter(m=>m.provider===modelProvider&&m.available!==false)
 const visibleModelGroups=modelGroups.filter(group=>providerModels.some(item=>item.group===group.id))
 const filteredModels=providerModels.filter(m=>m.group===modelGroup)
 if(authLoading)return <div className="auth-loading" dir="rtl"><div className="auth-orb">V</div><p>در حال بررسی نشست امن...</p></div>
 if(!authUser)return <main className="auth-screen" dir="rtl">{toast&&<div className={"spectra-toast "+toast.kind} role="status" aria-live="polite"><span>{toast.kind==='success'?'✓':toast.kind==='error'?'!':'i'}</span>{toast.message}<button onClick={()=>setToast(null)} aria-label="بستن">×</button></div>}<form className="auth-card"  onSubmit={submitLogin}><div className="auth-brand"><span>V</span><div><b>VORNEX.</b><small>S P E C T R A</small></div></div><p className="auth-kicker">PRIVATE OWNER WORKSPACE</p><h1>ورود به SPECTRA</h1><p className="auth-description">این محیط خصوصی است. برای دسترسی، با حساب مالک وارد شوید.</p>{authError&&<div className="auth-error" role="alert">{authError}</div>}<label><span>نام کاربری</span><input autoComplete="username" value={loginUsername} onChange={e=>setLoginUsername(e.target.value)} required/></label><label><span>رمز عبور</span><input type="password" autoComplete="current-password" value={loginPassword} onChange={e=>setLoginPassword(e.target.value)} required/></label><button type="submit" disabled={authBusy||!loginUsername.trim()||!loginPassword}>{authBusy?'در حال ورود...':'ورود امن'}</button><small>حساب عمومی وجود ندارد؛ حساب مالک باید از طریق مدیریت محلی Django ساخته شود.</small></form></main>
 return <div className="app-shell" dir="rtl">
  <aside className={'sidebar '+(sidebar?'sidebar-open':'')}>
   <div className="sidebar-resize-handle" role="separator" aria-orientation="vertical" aria-label="Resize sidebar" onPointerDown={event=>{event.preventDefault();const el=event.currentTarget.parentElement;if(!el)return;const x=event.clientX;const w=el.getBoundingClientRect().width;const move=(e:PointerEvent)=>{const n=Math.max(220,Math.min(440,w+x-e.clientX));el.style.width=n+"px";el.style.flexBasis=n+"px"};const up=()=>{window.removeEventListener("pointermove",move);window.removeEventListener("pointerup",up)};window.addEventListener("pointermove",move);window.addEventListener("pointerup",up,{once:true})}}/><div className="brand"><div className="brand-logo">V<span/></div><div><b>VORNEX<span>.</span></b><small>S P E C T R A</small></div><button className="mobile-close" onClick={()=>setSidebar(false)}>×</button></div>
   <button className="new-chat" onClick={newChat}><span>＋</span> گفتگوی جدید <kbd>⌘ K</kbd></button>
   <button className="sidebar-audit-button" onClick={()=>void openAuditHistory()}>گزارش‌های بررسی سایت</button>
   <div className="section-label">فضای کاری</div><button className={'nav-active '+(workspace==='chat'?'':'nav-secondary')} onClick={()=>setWorkspace('chat')}><span>✳</span> دستیار هوشمند <i>01</i></button><button className={'nav-active '+(workspace==='prospects'?'':'nav-secondary')} onClick={()=>setWorkspace('prospects')}><span>⌖</span> مشتریان بالقوه <i>02</i></button>
   <button className={'nav-active nav-strategy '+(workspace==='strategy'?'':'nav-secondary')} onClick={()=>setWorkspace('strategy')}><span>◈</span> حافظه راهبردی و تحلیل نتایج <i>03</i></button>
   <div className="section-label history-label">گفتگوهای اخیر <span>{conversations.length}</span></div>
   <div className="history-list">{conversations.length===0?<p className="empty-history">هنوز گفتگویی ثبت نشده</p>:conversations.map(c=><div className={'history-row '+(current===c.id?'selected':'')} key={c.id}>
    {editing===c.id?<input autoFocus value={editTitle} onChange={e=>setEditTitle(e.target.value)} onKeyDown={e=>{if(e.key==='Enter')void rename(c.id);if(e.key==='Escape')setEditing(null)}} onBlur={()=>void rename(c.id)}/>:<button className="history-title" onClick={()=>void openChat(c.id)}>{c.pinned?'📌 ':''}{c.title}</button>}
        <details className="history-menu"><summary aria-label="گزینه‌های گفتگو">···</summary><div className="history-menu-pop"><button onClick={()=>void togglePin(c)}>{c.pinned?'برداشتن سنجاق':'سنجاق گفتگو'}</button><button onClick={()=>{setEditing(c.id);setEditTitle(c.title)}}>تغییر نام</button><button className="danger" onClick={()=>void remove(c.id)}>حذف گفتگو</button></div></details>
   </div>)}</div>
   <div className="sidebar-bottom"><div className="privacy"><span>◈</span><div><b>کنترل کامل در دست توست</b><small>کلیدهای API فقط روی بک‌اند می‌مانند.</small></div></div><div className="profile"><div className="profile-avatar">V</div><div><b>VORNEX Workspace</b><small>Personal intelligence</small></div><span className="online-dot"/></div></div>
  </aside>
  {sidebar&&<button className="scrim" onClick={()=>setSidebar(false)}/>}
  {toast&&<div className={"spectra-toast "+toast.kind} role="status" aria-live="polite"><span>{toast.kind==='success'?'✓':toast.kind==='error'?'!':'i'}</span>{toast.message}<button onClick={()=>setToast(null)} aria-label="بستن">×</button></div>}
  {auditHistoryOpen&&<div className="help-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setAuditHistoryOpen(false)}}><section className="help-dialog audit-history-dialog" role="dialog" aria-modal="true" aria-labelledby="audit-history-title"><button className="help-close" onClick={()=>setAuditHistoryOpen(false)} aria-label="بستن">×</button><div className="help-mark">◷</div><h2 id="audit-history-title">گزارش‌های ذخیره‌شده سایت</h2><p>نتیجه بررسی لینک‌ها اینجا نگهداری می‌شود؛ لازم نیست برای بازبینی دوباره سایت را اسکن کنی.</p>{auditHistoryBusy?<p>در حال بارگذاری...</p>:auditHistory.length?<><div className="audit-history-toolbar"><label><input type="checkbox" checked={selectedAuditIds.length===auditHistory.length&&auditHistory.length>0} onChange={e=>setSelectedAuditIds(e.target.checked?auditHistory.map(x=>x.id):[])}/> انتخاب همه</label><div><button disabled={!selectedAuditIds.length||auditDeleteBusy} onClick={()=>void deleteSelectedAudits(false)}>حذف انتخاب‌شده‌ها ({selectedAuditIds.length})</button><button disabled={auditDeleteBusy} onClick={()=>void deleteSelectedAudits(true)}>حذف همه</button></div></div><div className="audit-history-list">{auditHistory.map(item=><article key={item.id}><label className="audit-select"><input type="checkbox" checked={selectedAuditIds.includes(item.id)} onChange={()=>toggleAuditSelection(item.id)}/></label><div><b>{item.page_title||item.final_url||item.submitted_url}</b><small>{item.final_url||item.submitted_url}</small><small>{new Date(item.created_at).toLocaleString()} · HTTP {item.http_status??'-'}</small></div><button onClick={()=>void reopenAudit(item.id)} disabled={item.status!=='completed'}>باز کردن</button></article>)}</div></>:<p>گزارشی ذخیره نشده است.</p>}<button className="help-primary" onClick={()=>setAuditHistoryOpen(false)}>بستن</button></section></div>}
  {helpOpen&&<div className="help-backdrop" onMouseDown={e=>{if(e.target===e.currentTarget)setHelpOpen(false)}}><section className="help-dialog" role="dialog" aria-modal="true" aria-labelledby="workspace-help-title"><button className="help-close" onClick={()=>setHelpOpen(false)} aria-label="بستن">×</button><div className="help-mark">?</div><h2 id="workspace-help-title">{workspace==='chat'?'راهنمای دستیار هوشمند':workspace==='prospects'?'راهنمای مشتریان بالقوه':'راهنمای حافظه راهبردی و تحلیل نتایج'}</h2>{workspace==='chat'?<><p>این بخش نقطه شروع کار توست. لازم نیست همه ابزارهای دیگر را دستی مدیریت کنی.</p><ul><li><b>لینک سایت:</b> آدرس را وارد کن و از گزینه «تحلیل سایت» برای بررسی واقعی صفحات و شواهد استفاده کن.</li><li><b>تصویر و فایل:</b> اسکرین‌شات، PDF یا سند را پیوست کن و دقیق بگو چه چیزی باید بررسی شود.</li><li><b>تحلیل:</b> از دستیار بخواه یافته‌ها را اولویت‌بندی کند، اثر تجاری را توضیح دهد و قدم بعدی را پیشنهاد کند.</li><li><b>محدودیت:</b> نتیجه باید به شواهد متصل باشد؛ تصمیم و ارسال پیام خارجی با تأیید توست.</li></ul></>:workspace==='prospects'?<><p>این قسمت دفترچه پرونده شرکت‌هایی است که احتمال دارد به مشتری VORNEX تبدیل شوند.</p><ul><li><b>پرونده:</b> نام شرکت و وب‌سایت را ثبت کن؛ در صورت داشتن لینک، تحلیل سایت را اجرا کن.</li><li><b>شواهد:</b> اطلاعات از سایت یا منبع عمومی را با URL ثبت کن؛ ادعاهای بدون منبع قابل اتکا نیستند.</li><li><b>یافته‌ها:</b> مشکلات فنی مشاهده‌شده و اثر احتمالی آن‌ها بر کسب‌وکار را نگه دار.</li><li><b>هوش شرکت:</b> استخراج اطلاعات از شواهد انتخاب‌شده، پیشنهاد اولیه می‌سازد؛ قبل از پذیرش بررسی کن.</li><li><b>ارتباط و نتیجه:</b> پیش‌نویس پیام، تعامل‌ها و نتیجه واقعی را ثبت کن. هیچ پیامی خودکار ارسال نمی‌شود.</li></ul></>:<><p>این بخش قرار است به‌مرور تجربه جذب مشتری را ثبت کند؛ لازم نیست برای هر کار روزمره چیزی وارد کنی.</p><ul><li><b>پروفایل VORNEX:</b> خدمات و مهارت‌های واقعی را مشخص می‌کند تا دستیار چیزی را به‌اشتباه به تو نسبت ندهد.</li><li><b>حافظه راهبردی:</b> فقط درس‌هایی را ثبت کن که از تجربه واقعی جذب مشتری به دست آمده‌اند؛ مثلاً کدام منبع لید باکیفیت‌تری داشته است.</li><li><b>تحلیل نتایج:</b> آمار قراردادهای برده/باخته و پاسخ‌ها را از داده‌های ثبت‌شده جمع می‌کند؛ علت موفقیت را بدون شواهد اثبات نمی‌کند.</li><li><b>اگر هنوز داده نداری:</b> این قسمت را خالی بگذار؛ برای استفاده از دستیار لازم نیست فعلاً دستی آن را پر کنی.</li></ul></>}<button className="help-primary" onClick={()=>setHelpOpen(false)}>متوجه شدم</button></section></div>}
  <main className="main-panel">
   <header className="topbar"><button className="menu-button" onClick={()=>setSidebar(true)}>☰</button><div className="breadcrumbs"><span>Workspace</span><i>/</i><b>{workspace==='chat'?'دستیار هوشمند':workspace==='prospects'?'مشتریان بالقوه':'حافظه راهبردی و تحلیل نتایج'}</b></div><button className="workspace-help" onClick={()=>setHelpOpen(true)} aria-label="راهنمای این بخش" title="راهنمای این بخش">?</button><button className="audit-history-button" onClick={()=>void openAuditHistory()}>گزارش‌ها</button><div className="top-status"><span className="status-dot"/> متصل <div className="user-avatar">{authUser?.slice(0,1).toUpperCase()||'V'}</div><button className="logout-button" onClick={()=>void signOut()}>خروج</button></div></header>
   {workspace==='prospects'?<div className="workspace-scroll"><Prospects/></div>:workspace==='strategy'?<div className="workspace-scroll"><Strategy/></div>:<section className="chat-scroll">
    {messages.length===0?<div className="welcome">
     <div className="eyebrow"><span/> VORNEX / BUSINESS INTELLIGENCE <span/></div>
     
     <h1>از وب‌سایت تا <em>فرصت تجاری</em></h1><p className="welcome-description">SPECTRA اطلاعات عمومی، ساختار وب‌سایت و نشانه‌های فنی را بررسی می‌کند تا فرصت‌های واقعی همکاری را پیدا کنی؛ همراه با شواهد، اولویت و اقدام پیشنهادی.</p><form className="welcome-url-tool" onSubmit={e=>{e.preventDefault();void analyzeLink(quickUrl.trim())}}>
      <div className="welcome-url-copy"><b>تحلیل یک وب‌سایت را شروع کن</b><span>لینک سایت را وارد کن؛ SPECTRA صفحات عمومی را بررسی می‌کند و فرصت‌های مستند را گزارش می‌دهد.</span></div>
      <div className="welcome-url-input"><input dir="ltr" type="url" inputMode="url" placeholder="https://company.com" value={quickUrl} onChange={e=>setQuickUrl(e.target.value)}/><button type="submit" disabled={!/^https?:\/\//i.test(quickUrl.trim())||aiReviewBusy||busy}>{aiReviewBusy?'در حال بررسی...':'شروع تحلیل سایت'}</button></div></form>
     <div className="capabilities"><span>⌕ تحقیق و تحلیل</span><i/><span>◈ مبتنی بر شواهد</span><i/><span>✧ چندرسانه‌ای</span></div>
     <div className="starter-grid">{starter.map(([icon,title,desc])=><button key={title} onClick={()=>applyStarter(desc)}><span className="starter-icon">{icon}</span><span className="starter-copy"><b>{title}</b><small>{desc}</small></span><i>‹</i></button>)}</div>
    </div>:<div className="conversation"><div className="conversation-title"><span>گفتگوی جاری</span><small>{messages.length} پیام</small></div>{messages.map(m=><article className={'message '+m.role} key={m.id}><div className="message-avatar">{m.role==='assistant'?'✳':'V'}</div><div className="message-content"><div className="message-label">{m.role==='assistant'?'SPECTRA':''} {m.model&&<small>{m.model}</small>}</div><Suspense fallback={<div className="markdown-loading">در حال آماده‌سازی نمایش متن...</div>}><ChatMarkdown text={m.text} copyText={copyText} copiedAction={copiedAction}/></Suspense>{m.role==='assistant'&&<div className="message-actions"><button type="button" onClick={()=>void copyText(m.text,m.id)}>{copiedAction===m.id?'کپی شد':'کپی پاسخ'}</button></div>}{m.files?.map(f=><div className="message-file" key={f}>▤ {f}</div>)}</div></article>)}{busy&&<article className="message assistant"><div className="message-avatar">✳</div><div className="message-content"><div className="message-label">SPECTRA</div><div className="typing"><i/><i/><i/> در حال تحلیل و آماده‌سازی پاسخ</div></div></article>}<div ref={bottomRef}/></div>}
   </section>}
   {workspace==='chat'&&<footer className="composer-area">
    {error&&<div className="error-box">{error}</div>}
    {files.length>0&&<div className="file-queue">{files.map((f,i)=><div key={f.name+i}>▤ {f.name}<button onClick={()=>setFiles(v=>v.filter((_,n)=>n!==i))}>×</button></div>)}</div>}
    <div className="composer-tools"><div className="model-picker-wrap"><button className={'model-picker '+(modelOpen?'open':'')} onClick={()=>{if(!modelOpen){const active=models.find(m=>m.id===model);setModelProvider((active?.provider as 'gemini'|'openai')||'gemini');setModelGroup(active?.group||'recommended')}setModelOpen(v=>!v)}}><span className="model-spark">✦</span><span>مدل</span><b>{model}</b></button>{modelOpen&&<div className="model-menu">
      <div className="model-menu-title">انتخاب مدل</div>
      <div className="model-tabs"><button className={modelProvider==="gemini"?"active":""} onClick={()=>{setModelProvider("gemini");setModelGroup("recommended")}}>Gemini</button><button className={modelProvider==="openai"?"active":""} onClick={()=>{setModelProvider("openai");setModelGroup("recommended")}}>GPT</button></div><div className="model-tabs">{visibleModelGroups.map(g=><button key={g.id} className={modelGroup===g.id?'active':''} onClick={()=>setModelGroup(g.id)}>{g.label}</button>)}</div>
      {providerModels.length===0&&modelProvider==="openai"?<div className="model-empty"><b>در حال حاضر مدل GPT رایگان در دسترس نیست</b><span>فقط مدل‌هایی نمایش داده می‌شوند که هم با API Key شما در دسترس باشند و هم قیمت رسمی ورودی و خروجی آن‌ها صفر باشد. فهرست با هر بار بارگذاری از API و صفحه قیمت‌گذاری رسمی به‌روزرسانی می‌شود.</span></div>:models.length===0?<div className="model-empty"><b>هیچ مدل تأییدشده‌ای متصل نیست</b><span>وضعیت اتصال و کلید ارائه‌دهنده را بررسی کن. مدل‌های آزمایش‌نشده در فهرست نمایش داده نمی‌شوند.</span></div>:filteredModels.length?filteredModels.map(m=><button key={m.id} className={model===m.id?'chosen':''} onClick={()=>{setModel(m.id);setModelProvider(m.provider as 'gemini'|'openai');setModelOpen(false)}}><span>{m.name}</span>{model===m.id&&<i>✓</i>}<small>{m.provider} · {m.id}</small><small className="model-verification">{m.verification_status === "verified" ? "تست پاسخ موفق" : "موجود در کاتالوگ API · بدون تست زنده"}</small></button>):<div className="model-empty"><b>در این دسته مدل تأییدشده‌ای وجود ندارد</b><span>دسته‌های خالی پنهان می‌شوند؛ مدل‌های جدید پس از آزمایش واقعی اضافه خواهند شد.</span></div>}
     <div className="model-menu-note">تغییر مدل، تاریخچه همین گفتگو را تغییر نمی‌دهد.</div>
     </div>}</div><span className="model-hint">زمینه گفتگو بین مدل‌های متصل مشترک است.</span></div>
    {detectedUrl&&<div className="link-analysis-action"><span>لینک سایت شناسایی شد</span><button type="button" onClick={()=>void analyzeLink()} disabled={aiReviewBusy||busy}>{aiReviewBusy?'در حال بررسی و تحلیل...':'✦ تحلیل کامل سایت'}</button></div>}{aiReviewBusy&&auditProgress&&<div className="audit-progress audit-progress-compact" role="status" aria-live="polite"><div className="audit-progress-heading"><span>{auditProgress.message}</span><b>{auditProgress.percent}%</b></div><div className="audit-progress-track" dir="ltr"><i style={{width:`${auditProgress.percent}%`}}/></div><div className="audit-progress-meta"><span>{auditProgress.pages_completed!==undefined?`${auditProgress.pages_completed} صفحه بررسی‌شده`: 'در حال آماده‌سازی'}</span><span>{auditProgress.pages_total?`هدف: ${auditProgress.pages_total} صفحه`: 'تحلیل تجاری و جمع‌بندی'}</span></div>{auditProgress.current_url&&<small className="audit-progress-url" dir="ltr">{auditProgress.current_url}</small>}</div>}<form className="composer" onSubmit={send}><input ref={fileRef} type="file" multiple accept="image/png,image/jpeg,image/webp,application/pdf,.docx,.xlsx,.txt,.md,.csv,.json,.log" hidden onChange={addFiles}/><button type="button" className="attach-button" title="افزودن فایل" onClick={()=>fileRef.current?.click()}>＋</button><textarea dir="auto" value={prompt} onChange={e=>setPrompt(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();void send()}}} placeholder="پیام خود را بنویسید یا فایل و تصویر پیوست کنید..." rows={1}/><button className="send-button" type="submit" aria-label="ارسال پیام" title="ارسال پیام" disabled={busy||(!prompt.trim()&&!files.length)}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21.7 2.3 14.2 21c-.4 1-1.8 1-2.2 0l-2.5-6.5-6.5-2.5c-1-.4-1-1.8 0-2.2l18.7-7.5Z"/><path d="m9.5 14.5 5-5"/></svg></button></form>
    <div className="composer-foot"><span>Enter برای ارسال · Shift + Enter برای خط جدید</span><span>پاسخ‌های هوش مصنوعی را در موارد مهم بررسی کن.</span></div>
   </footer>}
  </main>
 </div>
}
export default App
