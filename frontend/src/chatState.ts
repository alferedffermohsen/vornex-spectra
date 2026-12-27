export type Source = { title: string; url: string; snippet?: string; published_at?: string; evidence_type?: string; authority?: string; search_engine?: string }
export type SearchInfo = { state?: string; engine?: string; query?: string }
export type Artifact = { id: string; name: string; mime_type: string; size: number; kind: string; source?: string; url: string }
export type FileItem = { id: string; name: string; mime_type: string; size: number; url: string }
export type Message = { id: string; role: 'user' | 'assistant'; text: string; files?: string[]; model?: string; provider?: string; created_at?: string; sources?: Source[]; search_info?: SearchInfo; thinking_mode?: boolean; artifacts?: Artifact[]; file_items?: FileItem[] }
export type Model = { id: string; name: string; provider: string; group: 'recommended' | 'reasoning' | 'fast' | 'general'; capability?: string; available?: boolean; verification_status?: string; pricing?: string; pricing_url?: string; pricing_verified?: boolean; availability?: string; catalogue_source?: string; thinking_supported?: boolean; account_entitlement?: boolean }
export type Conversation = { id: string; title: string; model: string; provider?: string; pinned?: boolean; updated_at?: string; created_at?: string }
export type ProviderStatus = { configured: boolean; catalogue_status?: string; catalogue_error?: string; catalogue_message?: string; catalogue_sources?: string[]; catalogue_http_status?: number | null; catalogue_endpoints?: Record<string, { http_status: number | null; error: string }>; selectable_models?: number; catalogue_models?: number; image_catalogue_models?: number; chat_catalogue_status?: string; image_catalogue_status?: string }
export type ProviderStatuses = Record<string, ProviderStatus>

const fallback = (id: string, name: string, provider: string, group: Model['group'], pricing = 'paid_api', thinking = false): Model => ({
  id, name, provider, group, capability: 'chat', available: true, pricing, pricing_verified: true,
  catalogue_source: 'curated_candidate', verification_status: 'curated', availability: 'curated_candidate',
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
  fallback('gpt-6.3-astra', 'GPT-6.3 Astra', 'openai', 'general'),
  fallback('grok-4.7', 'Grok 4.7', 'xai', 'recommended', 'paid_api', true),
  fallback('grok-4.6', 'Grok 4.6', 'xai', 'reasoning', 'paid_api', true),
  fallback('grok-4.5', 'Grok 4.5', 'xai', 'general', 'paid_api', true),
  fallback('grok-4.3', 'Grok 4.3', 'xai', 'fast', 'paid_api', true),
]

const image = (id: string, name: string, provider: string): Model => ({ id, name, provider, group: 'general', capability: 'image', available: true, catalogue_source: 'curated_candidate' })

export const fallbackImageModels: Model[] = [
  image('grok-imagine-image-2.0', 'Grok Imagine 2.0', 'xai'),
  image('grok-imagine-image', 'Grok Imagine', 'xai'),
  image('gpt-image-2.6-sunburst', 'GPT Image 2.6 Sunburst', 'openai'),
  image('gpt-image-2.6-flare', 'GPT Image 2.6 Flare', 'openai'),
  image('gpt-image-2.5-sunburst', 'GPT Image 2.5 Sunburst', 'openai'),
  image('gpt-image-2.5-flare', 'GPT Image 2.5 Flare', 'openai'),
  image('gemini-nano-banana-3', 'Gemini Nano Banana 3', 'gemini'),
  image('gemini-nano-banana-2.1', 'Gemini Nano Banana 2.1', 'gemini'),
  image('gemini-3-pro-image', 'Gemini 3 Pro Image', 'gemini'),
  image('gemini-3.1-flash-image', 'Gemini 3.1 Flash Image', 'gemini'),
  image('gemini-3.1-flash-lite-image', 'Gemini 3.1 Flash Lite Image', 'gemini'),
]

export function sortConversations(items: Conversation[]): Conversation[] {
  return [...items].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || (b.updated_at || '').localeCompare(a.updated_at || ''))
}

export function isImageModel(item: Pick<Model, 'id' | 'capability'> | string): boolean {
  if (typeof item === 'string') return /^(?:gpt-image-|chatgpt-image-|dall-e-|grok-imagine-image|gemini-.*(?:image|nano-banana))/.test(item)
  return item.capability === 'image' || isImageModel(item.id)
}

export function websiteUrl(value: string): string {
  const match = (value || '').trim().match(/https?:\/\/[^\s<>"'«»“”]+|(?:^|[\s(:：،؛[«“‘])((?:www\.)?(?:[\p{L}\p{N}](?:[\p{L}\p{N}-]*[\p{L}\p{N}])?\.)+[\p{L}]{2,}(?::\d+)?(?:[/?#][^\s<>"'«»“”]*)?)/iu)
  const raw = (match?.[1] || match?.[0] || '').trim().replace(/[),.;!?؟\]،؛]+$/u, '')
  if (!raw) return ''
  const normalized = /^https?:\/\//i.test(raw) ? raw : 'https://' + raw
  try {
    const parsed = new URL(normalized)
    if (!['http:', 'https:'].includes(parsed.protocol) || !parsed.hostname.includes('.') || parsed.username || parsed.password) return ''
    return parsed.href
  } catch { return '' }
}

export function isWebsiteAnalysisRequest(value: string): boolean {
  const trimmed = (value || '').trim()
  const url = websiteUrl(trimmed)
  if (!url) return false
  if (trimmed === url || trimmed === url.replace(/\/$/, '') || trimmed === trimmed.split(/\s+/)[0]) return true
  return /(?:تحلیل|بررسی|ببرس|اسکن|خزش|ممیزی|ارزیابی|بازبینی|واکاوی|آنالیز|چک|audit|analy[sz]e|review|crawl|inspect|check|scan|evaluate)\s*(?:این|این وب|وب|سایت|وب‌سایت|website|site|page|url|link)?|(?:وب.?سایت|سایت|لینک|website|site|page|url|link)\s*(?:را|رو)?\s*(?:تحلیل|بررسی|اسکن|خزش|ممیزی|ارزیابی|بازبینی|واکاوی|آنالیز|چک|ببین)/iu.test(trimmed)
}

export function modelSelectable(item: Model): boolean {
  return Boolean(item?.id)
}

export function mergeModels(live: Model[] = [], catalogue: Model[] = []): Model[] {
  const merged = new Map<string, Model>()
  const priority = (item: Model) => item.catalogue_source === 'live_api' ? 3 : item.catalogue_source === 'configured' ? 2 : item.catalogue_source === 'curated_candidate' ? 1 : 0
  for (const [index, items] of [live, catalogue].entries()) {
    for (const raw of items) {
      if (!raw?.id || typeof raw.id !== 'string') continue
      const item = { ...raw, catalogue_source: raw.catalogue_source || (index === 0 ? 'live_api' : 'curated_candidate') }
      const previous = merged.get(item.id)
      if (!previous || priority(item) > priority(previous)) {
        merged.set(item.id, { ...previous, ...item, available: true, capability: isImageModel(item) ? 'image' : 'chat' })
      }
    }
  }
  return [...merged.values()]
}

export function providerForModel(model: string): 'gemini' | 'openai' | 'xai' {
  return /^(?:gpt-|dall-e-|chatgpt-image-)/.test(model) ? 'openai' : model.startsWith('grok-') ? 'xai' : 'gemini'
}

export function sectionForModel(model: string): 'gemini' | 'openai' | 'xai' | 'image' {
  return isImageModel(model) ? 'image' : providerForModel(model)
}

export function nextChatModel(selected: string, preferred: string, items: Model[]): string {
  const chat = items.filter(item => !isImageModel(item) && modelSelectable(item))
  if (chat.some(item => item.id === selected) || (modelFromId(selected) && !isImageModel(selected))) return selected
  if (chat.some(item => item.id === preferred)) return preferred
  return chat[0]?.id || ''
}

export function nextImageModel(selected: string, preferred: string, items: Model[]): string {
  const images = items.filter(item => isImageModel(item) && modelSelectable(item))
  if (images.some(item => item.id === selected) || (modelFromId(selected) && isImageModel(selected))) return selected
  if (images.some(item => item.id === preferred)) return preferred
  return images[0]?.id || ''
}

export function modelName(model: string, items: Model[]): string {
  return items.find(item => item.id === model)?.name || model || 'انتخاب مدل'
}

export function modelFromId(id: string): Model | null {
  if (!/^(?:gemini-|gpt-|dall-e-|chatgpt-image-|grok-)/.test(id)) return null
  const known = [...fallbackModels, ...fallbackImageModels].find(item => item.id === id)
  if (known) return known
  const provider = providerForModel(id)
  const name = provider === 'xai' ? 'Grok ' + id.replace(/^grok-/, '') : provider === 'openai' ? 'GPT ' + id.replace(/^gpt-/, '') : id.replace(/-/g, ' ')
  const thinking = provider === 'xai' && /^grok-4\.(3|5|6|7)(?:-(?:latest|\d{4}-\d{2}-\d{2}))?$/.test(id)
  return { id, name, provider, group: 'general', capability: isImageModel(id) ? 'image' : 'chat', available: true, catalogue_source: 'curated_candidate', thinking_supported: thinking }
}

export function providerStatusMessage(status?: ProviderStatus, capability: 'chat' | 'image' = 'chat'): string {
  if (!status) return ''
  if (capability === 'chat' && status.chat_catalogue_status === 'available') return ''
  if (capability === 'image' && status.image_catalogue_status === 'available') return ''
  if (status.catalogue_message) return status.catalogue_message
  if (status.configured === false || status.catalogue_status === 'not_configured') return 'کلید این ارائه‌دهنده در بک‌اند تنظیم نشده است.'
  if (status.catalogue_status === 'partial') return 'بخشی از فهرست زنده در دسترس است؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.'
  if (status.catalogue_status === 'unavailable') return 'فهرست زنده در دسترس نیست؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.'
  return ''
}

export function modelVerificationLabel(_item: Model): string {
  return ''
}

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function chatIdFromPath(path: string): string | null {
  const pathname = path.split(/[?#]/)[0]
  const match = /^\/chat\/([^/]+)\/?$/.exec(pathname)
  return match && uuidPattern.test(match[1]) ? match[1].toLowerCase() : null
}

export function chatPath(id: string): string {
  return uuidPattern.test(id) ? '/chat/' + id.toLowerCase() : '/'
}

export function isChatRoute(path: string): boolean {
  return /^\/chat(?:\/|$)/.test(path.split(/[?#]/)[0])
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
