import { Check, ChevronDown, CircleHelp, Image, RefreshCw, Sparkles, X } from 'lucide-react'
import type { RefObject } from 'react'
import { isImageModel, modelName, providerStatusMessage, type Model, type ProviderStatuses } from './chatState'

export type ModelSection = 'gemini' | 'openai' | 'xai' | 'image'

const sections: { id: ModelSection; label: string }[] = [
  { id: 'gemini', label: 'Gemini' },
  { id: 'openai', label: 'OpenAI / GPT' },
  { id: 'xai', label: 'Grok / xAI' },
  { id: 'image', label: 'تولید تصویر' },
]

const providerLabel = (provider: string) => provider === 'openai' ? 'OpenAI' : provider === 'xai' ? 'Grok' : 'Gemini'

type Props = {
  open: boolean
  busy: boolean
  model: string
  models: Model[]
  imageModels: Model[]
  section: ModelSection
  loading: boolean
  catalogueError: boolean
  providers: ProviderStatuses
  menuRef: RefObject<HTMLDivElement | null>
  onToggle: () => void
  onClose: () => void
  onSection: (section: ModelSection) => void
  onChoose: (model: Model) => void
  onRetry: () => void
}

export default function ModelPicker({ open, busy, model, models, imageModels, section, loading, catalogueError, providers, menuRef, onToggle, onClose, onSection, onChoose, onRetry }: Props) {
  const all = [...models, ...imageModels]
  const selected = all.find(item => item.id === model)
  const visible = section === 'image' ? imageModels : models.filter(item => item.provider === section && !isImageModel(item))
  const statusProvider = section === 'image' ? (selected?.provider || visible[0]?.provider) : section
  const status = statusProvider ? providers[statusProvider] : undefined
  const statusMessage = providerStatusMessage(status, section === 'image' ? 'image' : 'chat')
  return <div className="model-picker-wrap">
    <button type="button" className={'model-picker ' + (open ? 'open' : '')} aria-expanded={open} aria-haspopup="dialog" title={modelName(model, all)} disabled={busy} onClick={onToggle}>
      <span className="model-spark">{selected && isImageModel(selected) ? <Image size={16}/> : <Sparkles size={16}/>}</span>
      <span>{selected && isImageModel(selected) ? 'تولید تصویر' : 'مدل'}</span><b>{modelName(model, all)}</b><i aria-hidden="true"><ChevronDown size={15}/></i>
    </button>
    {open && <div ref={menuRef} className="model-menu" role="dialog" aria-label="انتخاب مدل">
      <div className="model-menu-title"><div><b>انتخاب مدل</b><small>فهرست و وضعیت ارائه‌دهنده‌ها</small></div><button type="button" aria-label="بستن انتخاب مدل" onClick={onClose}><X size={18}/></button></div>
      <div className="model-tabs model-provider-tabs" aria-label="ارائه‌دهنده‌ها">{sections.map(item => <button type="button" key={item.id} className={section === item.id ? 'active' : ''} aria-pressed={section === item.id} onClick={() => onSection(item.id)}>{item.id === 'image' && <Image size={14}/>} {item.label}</button>)}</div>
      {loading && <div className="model-empty model-loading" role="status"><RefreshCw size={13} className="model-spin"/> در حال دریافت فهرست زنده…</div>}
      {!loading && catalogueError && <div className="model-provider-status model-provider-warning" role="status"><CircleHelp size={16}/><span>فهرست زنده در دسترس نیست؛ مدل‌های شناخته‌شده همچنان قابل انتخاب‌اند.</span><button type="button" className="model-retry" onClick={onRetry}><RefreshCw size={13}/> تلاش دوباره</button></div>}
      {!loading && !catalogueError && status && <div className={'model-provider-status ' + (statusMessage ? 'model-provider-warning' : 'model-provider-ready')} role="status"><span className="model-status-dot"/><span>{statusMessage || (status.catalogue_status === 'available' || (section === 'image' ? status.image_catalogue_status : status.chat_catalogue_status) === 'available' ? 'فهرست زنده تأیید شد؛ دسترسی به تولید ممکن است به اعتبار حساب بستگی داشته باشد.' : 'وضعیت فهرست زنده هنوز تأیید نشده است.')}</span>{statusMessage && status.configured && <button type="button" className="model-retry" onClick={onRetry}><RefreshCw size={13}/> تلاش دوباره</button>}</div>}
      <div className="model-list">{visible.map(item => <button type="button" key={item.id} className={'model-option ' + (model === item.id ? 'chosen' : '')} aria-pressed={model === item.id} title={item.id} onClick={() => onChoose(item)}><span className="model-option-title"><b>{item.name}</b>{section === 'image' && <small className="model-provider-badge">{providerLabel(item.provider)}</small>}</span>{model === item.id && <i aria-hidden="true"><Check size={17}/></i>}</button>)}</div>
      {!visible.length && !loading && <div className="model-empty"><span>مدلی برای این بخش یافت نشد.</span></div>}
    </div>}
  </div>
}
