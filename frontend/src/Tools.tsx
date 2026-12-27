import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowUpRight,
  Check,
  ExternalLink,
  FileText,
  Globe2,
  History,
  LoaderCircle,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { apiFetch } from "./api";
import { notify } from "./ui";
import Modal from "./Modal";
import {
  safeSourceUrl,
  sourceEvidenceLabel,
  sourceHost,
  type SearchInfo,
  type Source,
} from "./chatState";

export function SearchTool({
  onClose,
  onUseUrl,
}: {
  onClose: () => void;
  onUseUrl: (url: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Source[]>([]);
  const [state, setState] = useState<SearchInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const search = async (event: FormEvent) => {
    event.preventDefault();
    if (!query.trim() || busy) return;
    setBusy(true);
    setError("");
    setResults([]);
    setState(null);
    try {
      const response = await apiFetch(
        "/api/ai/search/?q=" + encodeURIComponent(query.trim()),
      );
      const data = await response.json().catch(() => null);
      if (!response.ok || !data)
        throw new Error("جست‌وجو انجام نشد؛ دوباره تلاش کن.");
      setResults(Array.isArray(data.sources) ? data.sources : []);
      setState(data);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "ارتباط با جست‌وجوی وب برقرار نشد.",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title="جست‌وجوی وب"
      subtitle="برای خبرها و اطلاعات تازه؛ منابع عمومی را با لینک ببین."
      onClose={onClose}
      wide
    >
      <form className="search-form" onSubmit={search}>
        <label className="search-field">
          <Search size={20} />
          <input
            data-autofocus
            dir="auto"
            maxLength={400}
            placeholder="مثلاً آخرین اخبار هوش مصنوعی"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
        <button className="primary-button" disabled={busy || !query.trim()}>
          {busy ? (
            <LoaderCircle size={18} className="spin" />
          ) : (
            <Search size={18} />
          )}{" "}
          جست‌وجو
        </button>
      </form>
      {error && (
        <p className="inline-error" role="alert">
          {error}
        </p>
      )}
      {busy && (
        <div className="tool-empty" role="status">
          <LoaderCircle size={25} className="spin" /> در حال جست‌وجوی منابع…
        </div>
      )}
      {!busy && state && !results.length && (
        <div className="tool-empty">
          <Globe2 size={28} />
          <p>
            {state.state === "unavailable"
              ? "جست‌وجوی زنده در دسترس نبود؛ کمی بعد دوباره تلاش کن."
              : "نتیجه‌ای پیدا نشد؛ عبارت کوتاه‌تر یا دقیق‌تری امتحان کن."}
          </p>
        </div>
      )}
      {results.length > 0 && (
        <>
          <div className="tool-results-meta">
            <span>{results.length} منبع عمومی</span>
            <small>{state?.engine || ""}</small>
          </div>
          <div className="search-results">
            {results
              .filter((item) => safeSourceUrl(item.url))
              .map((item) => (
                <article key={item.url}>
                  <div>
                    <a
                      href={safeSourceUrl(item.url)}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <b>{item.title}</b>
                      <ExternalLink size={15} />
                    </a>
                    <small dir="ltr">{sourceHost(item.url)}</small>
                  </div>
                  <span className="source-label">
                    {item.authority === "official" ? "منبع رسمی · " : ""}
                    {sourceEvidenceLabel(item)}
                  </span>
                  {item.snippet && <p>{item.snippet}</p>}
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => onUseUrl(item.url)}
                  >
                    بررسی این لینک <ArrowUpRight size={16} />
                  </button>
                </article>
              ))}
          </div>
        </>
      )}
    </Modal>
  );
}

export type AuditItem = {
  id: string;
  page_title?: string;
  submitted_url: string;
  final_url?: string;
  status: string;
  created_at: string;
  http_status?: number;
};

export function AuditHistory({
  onClose,
  onOpen,
}: {
  onClose: () => void;
  onOpen: (id: string) => void;
}) {
  const [items, setItems] = useState<AuditItem[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const response = await apiFetch("/api/audits/");
      const data = await response.json();
      if (!response.ok) throw new Error("گزارش‌ها دریافت نشدند.");
      setItems(data.items || []);
      setSelected([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "گزارش‌ها دریافت نشدند.");
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, []);
  const remove = async () => {
    if (!selected.length || busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch("/api/audits/", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: selected }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error("حذف گزارش‌ها انجام نشد.");
      setItems((current) =>
        current.filter(
          (item) => !(data.deleted_ids || selected).includes(item.id),
        ),
      );
      setSelected([]);
      setConfirm(false);
      notify("گزارش‌های انتخاب‌شده حذف شدند.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "حذف گزارش‌ها انجام نشد.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title="گزارش‌های وب‌سایت"
      subtitle="نتیجه‌های ذخیره‌شده؛ بدون نیاز به بررسی دوبارهٔ سایت."
      onClose={onClose}
      wide
    >
      <div className="history-toolbar">
        <span>
          {items.length ? `${items.length} گزارش` : "گزارش‌های حساب شما"}
        </span>
        <button
          type="button"
          className="text-button"
          onClick={() => void load()}
          disabled={loading}
        >
          <RefreshCw size={16} /> به‌روزرسانی
        </button>
        {items.length > 0 && (
          <button
            type="button"
            className="text-button danger"
            disabled={!selected.length || busy}
            onClick={() => setConfirm(true)}
          >
            <Trash2 size={16} /> حذف انتخاب‌شده‌ها ({selected.length})
          </button>
        )}
      </div>
      {error && (
        <p className="inline-error" role="alert">
          {error}
        </p>
      )}
      {confirm && (
        <div className="confirm-bar">
          <span>گزارش‌های انتخاب‌شده حذف شوند؟</span>
          <button type="button" onClick={() => setConfirm(false)}>
            انصراف
          </button>
          <button
            type="button"
            className="danger"
            disabled={busy}
            onClick={() => void remove()}
          >
            حذف
          </button>
        </div>
      )}
      {loading ? (
        <div className="tool-empty" role="status">
          <LoaderCircle size={25} className="spin" /> در حال دریافت گزارش‌ها…
        </div>
      ) : !items.length ? (
        <div className="tool-empty">
          <History size={30} />
          <p>هنوز گزارشی ذخیره نشده است.</p>
        </div>
      ) : (
        <div className="audit-list">
          {items.map((item) => (
            <article key={item.id}>
              <input
                type="checkbox"
                aria-label={"انتخاب " + (item.page_title || item.submitted_url)}
                checked={selected.includes(item.id)}
                onChange={() =>
                  setSelected((current) =>
                    current.includes(item.id)
                      ? current.filter((id) => id !== item.id)
                      : [...current, item.id],
                  )
                }
              />
              <div>
                <b>{item.page_title || item.final_url || item.submitted_url}</b>
                <small dir="ltr">{item.final_url || item.submitted_url}</small>
                <span className={"audit-status " + item.status}>
                  {item.status === "completed"
                    ? "تکمیل‌شده"
                    : item.status === "running"
                      ? "در حال بررسی"
                      : item.status === "cancelled"
                        ? "متوقف‌شده"
                        : "ناموفق"}
                </span>
              </div>
              <button
                type="button"
                className="icon-button"
                aria-label={
                  "بازکردن " + (item.page_title || item.submitted_url)
                }
                onClick={() => onOpen(item.id)}
              >
                <ArrowUpRight size={20} />
              </button>
            </article>
          ))}
        </div>
      )}
    </Modal>
  );
}

export function FilesTool({
  onClose,
  onUpload,
  onPdf,
}: {
  onClose: () => void;
  onUpload: () => void;
  onPdf: () => void;
}) {
  return (
    <Modal
      title="فایل و PDF"
      subtitle="یک فایل را بررسی کن یا خروجی PDF بساز."
      onClose={onClose}
    >
      <div className="file-tool-options">
        <button type="button" onClick={onUpload}>
          <FileText size={25} />
          <b>پیوست فایل</b>
          <small>تا ۵ فایل، مجموعاً تا ۲۰ مگابایت</small>
        </button>
        <button type="button" onClick={onPdf}>
          <ArrowUpRight size={25} />
          <b>ساخت PDF</b>
          <small>موضوع یا متن دلخواهت را بنویس</small>
        </button>
      </div>
      <p className="help-note">
        <ShieldCheck size={17} /> فایل‌ها فقط در همین گفتگو قابل دسترسی‌اند.
      </p>
    </Modal>
  );
}

export function HelpTool({ onClose }: { onClose: () => void }) {
  return (
    <Modal
      title="چطور می‌تونم کمکت کنم؟"
      subtitle="ابزارهای SPECTRA در یک فضای خصوصی و ساده."
      onClose={onClose}
    >
      <div className="help-items">
        <div>
          <Globe2 size={23} />
          <span>
            <b>تحلیل وب‌سایت</b>
            <small>
              لینک عمومی را وارد کن؛ صفحات، ساختار و یافته‌های فنی بررسی
              می‌شوند.
            </small>
          </span>
        </div>
        <div>
          <Search size={23} />
          <span>
            <b>جست‌وجوی وب</b>
            <small>
              برای اطلاعات تازه، جست‌وجو کن یا حالت وب را روشن بگذار.
            </small>
          </span>
        </div>
        <div>
          <FileText size={23} />
          <span>
            <b>فایل و PDF</b>
            <small>فایل پیوست کن یا از دستیار بخواه PDF بسازد.</small>
          </span>
        </div>
        <div>
          <ShieldCheck size={23} />
          <span>
            <b>خصوصی و شخصی</b>
            <small>
              در بخش شخصی‌سازی مشخص کن دستیار چه چیزی دربارهٔ تو بداند.
            </small>
          </span>
        </div>
      </div>
      <p className="help-note">
        <Check size={17} /> هیچ پیام یا اقدامی بدون تأیید تو به بیرون ارسال
        نمی‌شود.
      </p>
    </Modal>
  );
}
