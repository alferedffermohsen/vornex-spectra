export type Source = { title: string; url: string; snippet?: string; published_at?: string }
export type SearchInfo = { state?: string; engine?: string; query?: string }
export type Message = { id: string; role: 'user' | 'assistant'; text: string; files?: string[]; model?: string; provider?: string; created_at?: string; sources?: Source[]; search_info?: SearchInfo }
export type Model = { id: string; name: string; provider: string; group: 'recommended' | 'reasoning' | 'fast' | 'general'; capability?: string; available?: boolean; verification_status?: string; pricing?: string; pricing_url?: string; pricing_verified?: boolean; availability?: string; catalogue_source?: string }
export type Conversation = { id: string; title: string; model: string; provider?: string; pinned?: boolean; updated_at?: string; created_at?: string }

export function sortConversations(items: Conversation[]): Conversation[] {
  return [...items].sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)) || (b.updated_at || '').localeCompare(a.updated_at || ''))
}

export function mergeModels(live: Model[] = [], catalogue: Model[] = []): Model[] {
  const seen = new Set<string>()
  return [...live, ...catalogue].filter(item => {
    if (!item?.id || seen.has(item.id)) return false
    seen.add(item.id)
    return true
  })
}

export function providerForModel(model: string): 'gemini' | 'openai' {
  return model.startsWith('gpt-') ? 'openai' : 'gemini'
}

export function nextChatModel(selected: string, preferred: string, items: Model[]): string {
  if (items.some(item => item.id === selected && item.available !== false)) return selected
  if (items.some(item => item.id === preferred && item.available !== false)) return preferred
  return items.find(item => item.available !== false)?.id || ''
}

export function modelName(model: string, items: Model[]): string {
  return items.find(item => item.id === model)?.name || model || 'انتخاب مدل'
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

export function parseSseFrame(frame: string): Record<string, any> | null {
  const lines = frame.split('\n').filter(line => line.startsWith('data:'))
  if (!lines.length) return null
  try { return JSON.parse(lines.map(line => line.slice(5).trimStart()).join('\n')) } catch { return null }
}
