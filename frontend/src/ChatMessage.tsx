import { lazy, Suspense, useState } from "react";
import {
  ArrowDownToLine,
  Check,
  Copy,
  FileText,
  Globe2,
  Sparkles,
} from "lucide-react";
import { apiFetch } from "./api";
import { notify } from "./ui";
import {
  formatMessageTime,
  safeSourceUrl,
  sourceEvidenceLabel,
  sourceHost,
  type Message,
} from "./chatState";

const ChatMarkdown = lazy(() => import("./ChatMarkdown"));
async function downloadFile(url: string, name: string) {
  try {
    const response = await apiFetch(url);
    if (!response.ok) throw new Error("دانلود فایل انجام نشد.");
    const object = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = object;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(object), 1000);
  } catch (err) {
    notify(
      err instanceof Error ? err.message : "دانلود فایل انجام نشد.",
      "error",
    );
  }
}

export function BrandMark({ small = false }: { small?: boolean }) {
  return (
    <svg
      className={small ? "brand-mark small" : "brand-mark"}
      viewBox="0 0 48 48"
      fill="none"
      aria-hidden="true"
    >
      <path
        d="M6 10.5h12.4l5.6 10.7 5.6-10.7H42L24 40 6 10.5Z"
        fill="currentColor"
      />
      <path d="M15.8 10.5 24 26l8.2-15.5H15.8Z" fill="#0c0d16" />
      <path d="M24 26 6 10.5h12.4L24 26Z" fill="#b8a4ff" />
      <path d="M24 26 42 10.5H29.6L24 26Z" fill="#f0eaff" />
    </svg>
  );
}

export default function ChatMessage({
  message,
  onCopy,
}: {
  message: Message;
  onCopy: (text: string) => Promise<boolean>;
}) {
  const [copied, setCopied] = useState("");
  const copy = async (text: string, key: string) => {
    if (await onCopy(text)) {
      setCopied(key);
      window.setTimeout(() => setCopied(""), 1800);
    }
  };
  const assistant = message.role === "assistant";
  return (
    <article className={"message " + (assistant ? "assistant" : "user")}>
      <div className="message-avatar">
        {assistant ? <BrandMark small /> : <span>تو</span>}
      </div>
      <div className="message-content">
        <header className="message-header">
          <b>{assistant ? "SPECTRA" : "تو"}</b>
          {assistant && message.model && <span dir="ltr">{message.model}</span>}
          <time>{formatMessageTime(message.created_at)}</time>
        </header>
        {message.files && message.files.length > 0 && (
          <div className="message-files">
            {message.files.map((file, index) => (
              <span key={file + index}>
                <FileText size={15} />
                {file}
              </span>
            ))}
          </div>
        )}
        {message.text ? (
          assistant ? (
            <Suspense
              fallback={
                <p className="user-text" dir="auto">
                  {message.text}
                </p>
              }
            >
              <ChatMarkdown
                text={message.text}
                copiedAction={copied}
                copyText={copy}
              />
            </Suspense>
          ) : (
            <p className="user-text" dir="auto">
              {message.text}
            </p>
          )
        ) : (
          <div className="typing" role="status">
            <i />
            <i />
            <i />
            <span>
              {message.search_info?.state === "searching"
                ? "در حال جست‌وجو و آماده‌سازی پاسخ"
                : message.thinking_mode
                  ? "در حال بررسی عمیق‌تر"
                  : "در حال آماده‌سازی پاسخ"}
            </span>
          </div>
        )}
        {Boolean(message.sources?.length) && (
          <div className="message-sources">
            <div>
              <Globe2 size={15} />
              <b>منابع</b>
            </div>
            {message.sources
              ?.filter((source) => safeSourceUrl(source.url))
              .map((source) => (
                <a
                  key={source.url}
                  href={safeSourceUrl(source.url)}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={sourceEvidenceLabel(source)}
                >
                  <span>{source.title || sourceHost(source.url)}</span>
                  <small>{sourceHost(source.url)}</small>
                </a>
              ))}
          </div>
        )}
        {Boolean(message.artifacts?.length) && (
          <div className="message-artifacts">
            {message.artifacts?.map((artifact) => (
              <a
                key={artifact.id}
                href={artifact.url}
                download={artifact.name}
                onClick={(event) => {
                  if (artifact.url.startsWith("/api/")) {
                    event.preventDefault();
                    void downloadFile(artifact.url, artifact.name);
                  }
                }}
              >
                <span>
                  <FileText size={22} />
                </span>
                <div>
                  <b>{artifact.name}</b>
                  <small>{artifact.mime_type || "فایل آماده دانلود"}</small>
                </div>
                <ArrowDownToLine size={19} />
              </a>
            ))}
          </div>
        )}
        {Boolean(message.file_items?.length) && (
          <div className="message-artifacts">
            {message.file_items
              ?.filter(
                (item) =>
                  !message.artifacts?.some(
                    (artifact) => artifact.id === item.id,
                  ),
              )
              .map((item) => (
                <a
                  key={item.id}
                  href={item.url}
                  download={item.name}
                  onClick={(event) => {
                    if (item.url.startsWith("/api/")) {
                      event.preventDefault();
                      void downloadFile(item.url, item.name);
                    }
                  }}
                >
                  <span>
                    <FileText size={20} />
                  </span>
                  <div>
                    <b>{item.name}</b>
                    <small>{item.mime_type}</small>
                  </div>
                  <ArrowDownToLine size={18} />
                </a>
              ))}
          </div>
        )}
        {assistant && message.text && (
          <div className="message-actions">
            <button
              type="button"
              onClick={() => void copy(message.text, "message")}
              aria-label="کپی پاسخ"
            >
              {copied === "message" ? <Check size={16} /> : <Copy size={16} />}{" "}
              {copied === "message" ? "کپی شد" : "کپی پاسخ"}
            </button>
            <span>
              <Sparkles size={13} /> پاسخ‌ها ممکن است خطا داشته باشند.
            </span>
          </div>
        )}
      </div>
    </article>
  );
}
