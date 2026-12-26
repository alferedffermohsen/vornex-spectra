import { useEffect, useRef, useState, type FormEvent } from 'react'
import { apiFetch } from './api'
import { ArrowUpRight, ChevronRight, Globe2, Search, X } from 'lucide-react'
import { safeSourceUrl, sourceEvidenceLabel, sourceHost, type SearchInfo, type Source } from './chatState'

export default function WebSearchPanel({
  open,
  onClose,
  onUseUrl,
}: {
  open: boolean
  onClose: () => void
  onUseUrl?: (url: string) => void
}) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Source[]>([])
  const [state, setState] = useState<SearchInfo | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const dialog = useRef<HTMLElement>(null)
  const input = useRef<HTMLInputElement>(null)
  const request = useRef<AbortController | null>(null)

  useEffect(() => {
    if (!open) return
    const previous = document.activeElement as HTMLElement | null
    input.current?.focus()
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        onClose()
        return
      }
      if (event.key !== 'Tab') return
      const items = Array.from(
        dialog.current?.querySelectorAll<HTMLElement>('button:not([disabled]),input:not([disabled]),a[href]') || [],
      )
      if (!items.length) {
        event.preventDefault()
        return
      }
      if (event.shiftKey && document.activeElement === items[0]) {
        event.preventDefault()
        items[items.length - 1].focus()
      } else if (!event.shiftKey && document.activeElement === items[items.length - 1]) {
        event.preventDefault()
        items[0].focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      request.current?.abort()
      if (previous?.isConnected) previous.focus()
    }
  }, [open, onClose])

  const search = async (event: FormEvent) => {
    event.preventDefault()
    if (!query.trim() || busy) return
    const controller = new AbortController()
    request.current?.abort()
    request.current = controller
    setBusy(true)
    setError('')
    setResults([])
    setState(null)
    try {
      const response = await apiFetch('/api/ai/search/?q=' + encodeURIComponent(query.trim()), {
        signal: controller.signal,
      })
      const data = await response.json().catch(() => null)
      if (controller.signal.aborted) return
      if (!data) throw new Error('پاسخ جست‌وجو معتبر نبود؛ دوباره تلاش کن.')
      if (!response.ok)
        throw new Error(
          data.error === 'query_too_long' ? 'عبارت جست‌وجو باید کوتاه‌تر باشد.' : 'جست‌وجو انجام نشد؛ دوباره تلاش کن.',
        )
      setResults(Array.isArray(data.sources) ? data.sources : [])
      setState({ state: data.state, engine: data.engine, query: data.query })
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'ارتباط با جست‌وجوی وب برقرار نشد.')
    } finally {
      if (request.current === controller) {
        request.current = null
        setBusy(false)
      }
    }
  }

  if (!open) return null
  return (
    <div
      className="help-backdrop web-search-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <section
        ref={dialog}
        className="help-dialog web-search-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="web-search-title"
      >
        <button className="help-close" aria-label="بستن جست‌وجوی وب" onClick={onClose}>
          <X size={20}/>
        </button>
        <div className="help-mark"><Globe2 size={24}/></div>
        <h2 id="web-search-title">جست‌وجوی وب</h2>
        <p>
          برای اخبار، اطلاعات تازه یا پیدا کردن یک وب‌سایت، عبارت مورد نظرت را وارد کن. نتایج با لینک منبع نمایش داده
          می‌شوند.
        </p>
        <form className="web-search-form" aria-busy={busy} onSubmit={search}>
          <input
            ref={input}
            dir="auto"
            value={query}
            maxLength={400}
            disabled={busy}
            onChange={(event) => {
              setQuery(event.target.value)
              setResults([])
              setState(null)
              setError('')
            }}
            placeholder="مثلاً: آخرین اخبار هوش مصنوعی"
          />
          <button disabled={busy || !query.trim()}><Search size={17}/>{busy ? 'در حال جست‌وجو…' : 'جست‌وجو'}</button>
        </form>
        {error && (
          <p className="search-unavailable" role="alert">
            {error}
          </p>
        )}
        {state?.state === 'unavailable' && (
          <p className="search-unavailable" role="status">
            جست‌وجوی زنده در دسترس نبود. کمی بعد دوباره تلاش کن یا لینک منبع را مستقیماً وارد کن.
          </p>
        )}
        {state?.state === 'empty' && (
          <p className="search-unavailable" role="status">
            عبارت قابل جست‌وجویی پیدا نشد؛ عبارت دقیق‌تری وارد کن.
          </p>
        )}
        {(state?.state === 'no_results' || (state?.state === 'ok' && results.length === 0)) && (
          <p className="search-unavailable" role="status">
            نتیجه‌ای پیدا نشد؛ عبارت کوتاه‌تر یا دقیق‌تری امتحان کن.
          </p>
        )}
        {results.length > 0 && (
          <>
            <div className="web-search-meta">
              <span>{results.length} منبع عمومی</span>
              <small>{state?.engine === 'official_reference' ? 'منبع رسمی' : state?.engine || ''}</small>
            </div>
            <ul className="web-search-results">
              {results
                .filter((source) => safeSourceUrl(source.url))
                .map((source) => (
                  <li key={source.url}>
                    <a href={safeSourceUrl(source.url)} target="_blank" rel="noopener noreferrer">
                      <b>{source.title}</b>
                      <small dir="ltr">{sourceHost(source.url)} <ArrowUpRight size={13}/></small>
                    </a>
                    <span className="source-evidence">{source.authority === 'official' ? 'منبع رسمی · ' : ''}{sourceEvidenceLabel(source)}</span>
                    {source.snippet && <p>{source.snippet}</p>}
                    {source.published_at && <time>{source.published_at}</time>}
                    {onUseUrl && (
                      <button className="web-search-use" type="button" onClick={() => onUseUrl(source.url)}>
                        <ChevronRight size={14}/> بررسی این لینک در گفتگو
                      </button>
                    )}
                  </li>
                ))}
            </ul>
          </>
        )}
      </section>
    </div>
  )
}
