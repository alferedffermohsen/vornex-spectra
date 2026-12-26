export type Source = { title: string; url: string; snippet?: string; published_at?: string; evidence_type?: string; authority?: string; search_engine?: string }
export type SearchInfo = { state?: string; engine?: string; query?: string }
export type Artifact = { id: string; name: string; mime_type: string; size: number; kind: string; source?: string; url: string }
export type FileItem = { id: string; name: string; mime_type: string; size: number; url: string }
export type Message = { id: string; role: 'user' | 'assistant'; text: string; files?: string[]; model?: string; provider?: string; created_at?: string; sources?: Source[]; search_info?: SearchInfo; thinking_mode?: boolean; artifacts?: Artifact[]; file_items?: FileItem[] }
export type Model = { id: string; name: string; provider: string; group: 'recommended' | 'reasoning' | 'fast' | 'general'; capability?: string; available?: boolean; verification_status?: string; pricing?: string; pricing_url?: string; pricing_verified?: boolean; availability?: string; catalogue_source?: string; thinking_supported?: boolean; account_entitlement?: boolean }
export type Conversation = { id: string; title: string; model: string; provider?: string; pinned?: boolean; updated_at?: string; created_at?: string }

const paidModelIds = new Set(['gpt-6-luna', 'gpt-6.1-terra', 'gpt-6.2-sol', 'gemini-4-carbon', 'gemini-4-neon', 'gemini-4-argon', 'gemini-3.1-pro-preview', 'gemini-3.1-pro-preview-customtools', 'grok-4.7', 'grok-4.6', 'grok-4.5', 'grok-4.3'])
const paidModel = (item: Model) => item.pricing === 'paid_api' || item.pricing === 'paid' || (paidModelIds.has(item.id) && item.pricing !== 'account_entitlement') || ((item.provider === 'openai' || item.provider === 'xai') && item.pricing !== 'account_entitlement' && item.pricing !== 'free_tier')

const fallback = (id: string, name: string, provider: string, group: Model['group'], pricing = 'paid_api', thinking = false): Model => ({
  id, name, provider, group, capability: 'chat', available: false, pricing, pricing_verified: true,
  catalogue_source: 'curated_candidate', verification_status: 'unverified', availability: pricing === 'paid_api' ? 'paid_api' : 'not_configured',
  account_entitlement: false, thinking_supported: thinking,
})

export const fallbackModels: Model[] = [
  fallback('gemini-4-hydrogen', 'Gemini 4 Hydrogen', 'gemini', 'recommended', 'free_tier', true),
  fallback('gemini-3.8-flash', 'Gemini 3.8 Flash', 'gemini', 'fast', 'free_tier', true),
  fallback('gemini-3.6-flash', 'Gemini 3.6 Flash', 'gemini', 'fast', 'free_tier', true),
  fallback('gemini-3.5-flash-lite', 'Gemini 3.5 Flash Lite', 'gemini', 'fast', 'free_tier', true),
  fallback('gemini-3.1-flash-lite', 'Gemini 3.1 Flash Lite', 'gemini', 'fast', 'free_tier', true),
  fallback('gemini-3-flash-preview', 'Gemini 3 Flash Preview', 'gemini', 'fast', 'free_tier', true),
  fallback('gemini-4-carbon', 'Gemini 4 Carbon', 'gemini', 'general'),
  fallback('gemini-4-neon', 'Gemini 4 Neon', 'gemini', 'general'),
  fallback('gemini-4-argon', 'Gemini 4 Argon', 'gemini', 'general'),
  fallback('gemini-3.1-pro-preview', 'Gemini 3.1 Pro Preview', 'gemini', 'reasoning'),
  fallback('gemini-3.1-pro-preview-customtools', 'Gemini 3.1 Pro Preview Customtools', 'gemini', 'reasoning'),
  fallback('gpt-6-luna', 'GPT-6 Luna', 'openai', 'recommended', 'paid_api', true),
  fallback('gpt-6.1-terra', 'GPT-6.1 Terra', 'openai', 'general'),
  fallback('gpt-6.2-sol', 'GPT-6.2 Sol', 'openai', 'general'),
  fallback('grok-4.7', 'Grok 4.7', 'xai', 'recommended', 'paid_api', true),
  fallback('grok-4.6', 'Grok 4.6', 'xai', 'reasoning', 'paid_api', true),
  fallback('grok-4.5', 'Grok 4.5', 'xai', 'general'),
  fallback('grok-4.3', 'Grok 4.3', 'xai', 'fast', 'paid_api', true),
]

export function sortConversations(items: Conversation[]): Conversation[] {
  return [...items].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || (b.updated_at || '').localeCompare(a.updated_at || ''))
}

export function modelSelectable(item: Model): boolean {
  return item.available !== false && !paidModel(item)
}

export function mergeModels(live: Model[] = [], catalogue: Model[] = []): Model[] {
  const merged = new Map<string, Model>()
  const normalize = (item: Model): Model => paidModel(item) && item.available !== false
    ? { ...item, available: false, availability: item.availability || 'catalogue_listed_paid', verification_status: item.verification_status || 'catalogue_listed' }
    : item
  for (const item of live) if (item?.id && modelSelectable(item) && !merged.has(item.id)) merged.set(item.id, normalize(item))
  for (const item of catalogue) if (item?.id && !merged.has(item.id)) merged.set(item.id, normalize(item))
  for (const item of live) if (item?.id && !modelSelectable(item)) merged.set(item.id, { ...merged.get(item.id), ...normalize(item) })
  return [...merged.values()]
}

export function providerForModel(model: string): 'gemini' | 'openai' | 'xai' {
  return model.startsWith('gpt-') ? 'openai' : model.startsWith('grok-') ? 'xai' : 'gemini'
}

export function nextChatModel(selected: string, preferred: string, items: Model[]): string {
  if (items.some(item => item.id === selected && modelSelectable(item))) return selected
  if (items.some(item => item.id === preferred && modelSelectable(item))) return preferred
  return items.find(modelSelectable)?.id || ''
}

export function modelName(model: string, items: Model[]): string {
  return items.find(item => item.id === model)?.name || model || 'انتخاب مدل'
}

export function modelVerificationLabel(item: Model): string {
  if (item.availability === 'catalogue_listed_paid') return 'در فهرست API؛ قابل انتخاب نیست'
  if (item.availability === 'catalogue_listed_unverified') return 'در فهرست API؛ دسترسی تأیید نشده'
  if (item.availability === 'catalogue_unavailable') return 'فهرست زنده در دسترس نیست'
  if (item.available === false && item.catalogue_source === 'curated_candidate') return 'مدل شناخته‌شده؛ دسترسی تأیید نشده'
  if (item.available === false) return 'دسترسی تأیید نشده'
  if (item.verification_status === 'verified') return 'تست پاسخ موفق'
  return 'موجود در فهرست API'
}

export function artifactIntent(prompt: string): 'pdf' | 'image' | null {
  const value = prompt.trim()
  if (!value || !/(بساز|ساخت|تولید|ایجاد|طراحی|رسم|تهیه|دریافت|خروجی|generate|create|make|render|draw|design|produce|build|export|convert)/i.test(value)) return null
  if (/(می[\s‌-]*توانی|می[\s‌-]*تونی|آیا|قابلیت|can you|could you|do you|are you able|is it possible)/i.test(value) && !/(لطفاً|لطفا|please)/i.test(value)) return null
  if (/(\bpdf\b|پی[\s‌-]*دی[\s‌-]*اف|فایل\s+پی)/i.test(value)) return 'pdf'
  if (/(\b(?:image|picture|photo|png|jpg|jpeg|poster|banner|card|chart|graph|diagram|flowchart)\b|تصویر|عکس|پوستر|کارت|بنر|نمودار|دیاگرام|فلوچارت)/i.test(value)) return 'image'
  return null
}

export function formatMessageTime(value?: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('fa-IR', { hour: '2-digit', minute: '2-digit' }).format(date)
}

export function safeSourceUrl(value: string): string {
  try {
    const url = new URL(value)
    return (url.protocol === 'https:' || url.protocol === 'http:') && !url.username && !url.password ? url.href : ''
  } catch { return '' }
}

export function sourceHost(value: string): string {
  try { return new URL(value).hostname.replace(/^www\./, '') } catch { return '' }
}

export function sourceEvidenceLabel(source: Source): string {
  if (source.evidence_type === 'page_excerpt') return 'متن صفحه دریافت شد'
  if (source.evidence_type === 'search_snippet') return 'خلاصه موتور جست‌وجو'
  return 'منبع عمومی'
}

export function parseSseFrame(frame: string): Record<string, any> | null {
  const lines = frame.split('\n').filter(line => line.startsWith('data:'))
  if (!lines.length) return null
  try { return JSON.parse(lines.map(line => line.slice(5).trimStart()).join('\n')) } catch { return null }
}
