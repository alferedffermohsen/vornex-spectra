export type Source = { title: string; url: string; snippet?: string; published_at?: string; evidence_type?: string; authority?: string; search_engine?: string }
export type SearchInfo = { state?: string; engine?: string; query?: string }
export type Artifact = { id: string; name: string; mime_type: string; size: number; kind: string; source?: string; url: string }
export type FileItem = { id: string; name: string; mime_type: string; size: number; url: string }
export type Message = { id: string; role: 'user' | 'assistant'; text: string; files?: string[]; model?: string; provider?: string; created_at?: string; sources?: Source[]; search_info?: SearchInfo; thinking_mode?: boolean; artifacts?: Artifact[]; file_items?: FileItem[] }
export type Model = { id: string; name: string; provider: string; group: 'recommended' | 'reasoning' | 'fast' | 'general'; capability?: string; available?: boolean; verification_status?: string; pricing?: string; pricing_url?: string; pricing_verified?: boolean; availability?: string; catalogue_source?: string; thinking_supported?: boolean; account_entitlement?: boolean }
export type Conversation = { id: string; title: string; model: string; provider?: string; pinned?: boolean; updated_at?: string; created_at?: string }

const paidModelIds = new Set(['gpt-6-luna', 'gpt-6.1-terra', 'gpt-6.2-sol', 'gemini-4-carbon', 'gemini-4-neon', 'gemini-4-argon', 'gemini-3.1-pro-preview', 'gemini-3.1-pro-preview-customtools', 'grok-4.7', 'grok-4.6', 'grok-4.3'])
const paidModel = (item: Model) => item.pricing === 'paid_api' || item.pricing === 'paid' || (paidModelIds.has(item.id) && item.pricing !== 'account_entitlement')

export function sortConversations(items: Conversation[]): Conversation[] {
  return [...items].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || (b.updated_at || '').localeCompare(a.updated_at || ''))
}

export function mergeModels(live: Model[] = [], catalogue: Model[] = []): Model[] {
  const seen = new Set<string>()
  return [...live, ...catalogue].filter(item => {
    if (!item?.id || seen.has(item.id)) return false
    if (paidModel(item) && (item.available !== false || item.catalogue_source !== 'curated_candidate')) return false
    seen.add(item.id)
    return true
  })
}

export function providerForModel(model: string): 'gemini' | 'openai' | 'xai' {
  return model.startsWith('gpt-') ? 'openai' : model.startsWith('grok-') ? 'xai' : 'gemini'
}

export function nextChatModel(selected: string, preferred: string, items: Model[]): string {
  const selectable = (item: Model) => item.available !== false && !paidModel(item)
  if (items.some(item => item.id === selected && selectable(item))) return selected
  if (items.some(item => item.id === preferred && selectable(item))) return preferred
  return items.find(selectable)?.id || ''
}

export function modelName(model: string, items: Model[]): string {
  return items.find(item => item.id === model)?.name || model || 'انتخاب مدل'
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
