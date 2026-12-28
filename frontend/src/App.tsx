import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  BrainCircuit,
  Check,
  ChevronLeft,
  CircleHelp,
  FileText,
  Globe2,
  History,
  Image,
  Link2,
  LoaderCircle,
  LogOut,
  Menu,
  MessageSquare,
  MoreHorizontal,
  Paperclip,
  Pencil,
  Pin,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { apiFetch } from "./api";
import { notify, type ToastKind } from "./ui";
import { buildAuditMarkdown } from "./auditReport";
import ModelPicker, { type ModelSection } from "./ModelPicker";
import ChatMessage, { BrandMark } from "./ChatMessage";
import Personalization, { type Profile } from "./Personalization";
import { AuditHistory, FilesTool, HelpTool, SearchTool } from "./Tools";
import Modal from "./Modal";
import {
  chatIdFromPath,
  chatPath,
  fallbackImageModels,
  fallbackModels,
  isImageModel,
  isWebsiteAnalysisRequest,
  mergeModels,
  modelFromId,
  nextChatModel,
  nextImageModel,
  parseSseFrame,
  sectionForModel,
  sortConversations,
  websiteUrl,
  type Conversation,
  type Message,
  type Model,
  type ProviderStatuses,
} from "./chatState";
import "./styles.css";

const errors: Record<string, string> = {
  authentication_required: "نشست منقضی شده؛ دوباره وارد شو.",
  ai_not_configured: "کلید ارائه‌دهندهٔ انتخاب‌شده در سرور تنظیم نشده است.",
  ai_provider_not_configured:
    "کلید ارائه‌دهندهٔ انتخاب‌شده در سرور تنظیم نشده است.",
  no_configured_models:
    "هیچ مدل فعالی متصل نیست؛ کلید ارائه‌دهنده را در تنظیمات سرور بررسی کن.",
  ai_provider_error:
    "سرویس هوش مصنوعی فعلاً پاسخ‌گو نیست؛ دوباره تلاش کن یا مدل دیگری انتخاب کن.",
  ai_rate_limited: "محدودیت موقت ارائه‌دهنده فعال است؛ کمی بعد دوباره تلاش کن.",
  invalid_url: "نشانی وب‌سایت معتبر نیست؛ یک لینک کامل با https:// وارد کن.",
  target_not_public: "فقط وب‌سایت‌های عمومی قابل بررسی‌اند.",
  dns_resolution_failed: "دامنه پیدا نشد؛ نشانی را بررسی کن.",
  website_unreachable: "ارتباط با وب‌سایت برقرار نشد یا زمان آن تمام شد.",
  website_response_unavailable: "وب‌سایت پاسخ HTML قابل بررسی برنگرداند؛ نشانی نهایی صفحه را امتحان کن.",
  unsupported_content_type: "این نشانی HTML وب‌سایت نیست؛ یک صفحه عمومی سایت را وارد کن.",
  sensitive_query_not_allowed: "نشانی شامل پارامتر حساس است؛ لینک عمومی صفحه را بدون آن وارد کن.",
  port_not_allowed: "فقط پورت‌های استاندارد HTTP و HTTPS قابل بررسی‌اند.",
  invalid_page_limit: "تعداد صفحات بررسی باید بین ۲ تا ۵۰۰۰ باشد.",
  robots_disallowed: "این سایت در robots.txt دسترسی به صفحه را مسدود کرده است.",
  robots_unavailable: "فایل robots.txt در دسترس یا قابل اعتماد نبود؛ برای رعایت دسترسی سایت، خزش انجام نشد.",
  audit_busy: "بررسی دیگری در حال اجراست؛ کمی بعد دوباره تلاش کن.",
  audit_cancelled: "بررسی سایت متوقف شد.",
  worker_start_failed: "اجرای بررسی سایت آغاز نشد؛ دوباره تلاش کن.",
  crawl_failed: "خزش سایت کامل نشد؛ دوباره تلاش کن.",
  inspection_failed: "بررسی مرورگر و HTML عمومی با خطا مواجه شد؛ دوباره تلاش کن.",
  browser_inspection_failed:
    "مرورگر نتوانست بررسی را کامل کند؛ دوباره تلاش کن.",
  request_limit_exceeded: "حجم درخواست یا فایل‌ها بیش از حد مجاز است.",
  conversation_not_found: "این گفتگو پیدا نشد یا به حساب دیگری تعلق دارد.",
};
const friendly = (
  value: unknown,
  fallback = "درخواست انجام نشد؛ دوباره تلاش کن.",
) =>
  typeof value === "string"
    ? errors[value] || value
    : value && typeof value === "object" && "code" in value
      ? errors[String(value.code)] ||
        ("message" in value && typeof value.message === "string"
          ? value.message
          : fallback)
      : fallback;
const uuid = () => crypto.randomUUID();
const delay = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = window.setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, ms);
    const abort = () => {
      window.clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal.addEventListener("abort", abort, { once: true });
  });
const technicalReport = (audit: any) => ({
  executive_summary:
    "بررسی فنی سایت تکمیل شد. یافته‌های مستند در همین گزارش آمده‌اند؛ تحلیل هوش مصنوعی در این نوبت در دسترس نبود.",
  overall_assessment: "mixed",
  opportunities: [],
  company_snapshot: [],
  visual_review: [],
  visual_review_status: "unavailable",
  limitations: [],
  next_step:
    "ابتدا یافته‌های فنی با اولویت بالا را بررسی کن و سپس همان صفحات را دوباره ارزیابی کن.",
  model: "",
  provider: "",
  ...(audit?.result?.ai_analysis || {}),
});

export default function App() {
  const [authLoading, setAuthLoading] = useState(true);
  const [authUser, setAuthUser] = useState<string | null>(null);
  const [authError, setAuthError] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [view, setView] = useState<"chat" | "personalization">("chat");
  const [mobileMenu, setMobileMenu] = useState(false);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationSearch, setConversationSearch] = useState("");
  const [current, setCurrent] = useState<string | null>(() =>
    chatIdFromPath(window.location.pathname),
  );
  const [messages, setMessages] = useState<Message[]>([]);
  const [prompt, setPrompt] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [quickUrl, setQuickUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [auditBusy, setAuditBusy] = useState(false);
  const [auditProgress, setAuditProgress] = useState<{
    percent: number;
    message: string;
    pages_completed?: number;
    pages_total?: number;
  } | null>(null);
  const [error, setError] = useState("");
  const [models, setModels] = useState<Model[]>(fallbackModels);
  const [images, setImages] = useState<Model[]>(fallbackImageModels);
  const [model, setModel] = useState("gemini-3.8-flash");
  const [defaultModel, setDefaultModel] = useState("gemini-3.8-flash");
  const [defaultImage, setDefaultImage] = useState(fallbackImageModels[0].id);
  const [providers, setProviders] = useState<ProviderStatuses>({});
  const [modelLoading, setModelLoading] = useState(true);
  const [catalogueError, setCatalogueError] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [modelSection, setModelSection] = useState<ModelSection>("gemini");
  const [web, setWeb] = useState<"auto" | "on" | "off">("auto");
  const [thinking, setThinking] = useState(false);
  const [tool, setTool] = useState<
    "search" | "history" | "help" | "files" | null
  >(null);
  const [menuId, setMenuId] = useState<string | null>(null);
  const [renameId, setRenameId] = useState<string | null>(null);
  const [renameTitle, setRenameTitle] = useState("");
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [toast, setToast] = useState<{
    message: string;
    kind: ToastKind;
  } | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const currentRef = useRef(current);
  const routeRef = useRef(window.location.pathname);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const modelWrap = useRef<HTMLDivElement>(null);
  const modelMenu = useRef<HTMLDivElement>(null);
  const sendAbort = useRef<AbortController | null>(null);
  const sendOperation = useRef<string | null>(null);
  const auditAbort = useRef<AbortController | null>(null);
  const auditOperation = useRef<string | null>(null);
  const auditStage = useRef<"crawl" | "ai">("crawl");
  const lastChat = useRef("gemini-3.8-flash");
  const selectionTouched = useRef(false);
  const sessionRequest = useRef<Promise<void> | null>(null);
  const openRequest = useRef(0);
  const modelRequest = useRef(0);
  const epoch = useRef(0);

  const navigate = useCallback((id: string | null, replace = false) => {
    const path = id ? chatPath(id) : "/";
    currentRef.current = id;
    setCurrent(id);
    if (window.location.pathname !== path) {
      if (replace) window.history.replaceState({}, "", path);
      else window.history.pushState({}, "", path);
    }
    routeRef.current = path;
  }, []);

  const checkSession = useCallback(() => {
    if (sessionRequest.current) return sessionRequest.current;
    sessionRequest.current = (async () => {
      setAuthLoading(true);
      try {
        const response = await apiFetch("/api/auth/session/");
        const data = await response.json();
        if (!response.ok)
          throw new Error("سرویس در دسترس نیست؛ کمی بعد دوباره تلاش کن.");
        setAuthUser(data.authenticated ? data.username : null);
        setAuthError("");
      } catch (err) {
        setAuthError(
          err instanceof Error ? err.message : "ارتباط با سرور برقرار نشد.",
        );
      } finally {
        setAuthLoading(false);
      }
    })().finally(() => {
      sessionRequest.current = null;
    });
    return sessionRequest.current;
  }, []);

  const refresh = useCallback(async () => {
    try {
      const response = await apiFetch("/api/ai/conversations/");
      const data = await response.json();
      if (response.ok) setConversations(sortConversations(data.items || []));
    } catch {
      /* The workspace remains usable while history refreshes. */
    }
  }, []);

  const loadModels = useCallback(async () => {
    const request = ++modelRequest.current;
    setModelLoading(true);
    setCatalogueError(false);
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 18000);
    try {
      const response = await apiFetch("/api/ai/models/", {
        signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok) throw new Error("catalogue");
      if (request !== modelRequest.current) return;
      const list = mergeModels(data.models, [
        ...(data.catalogue || []),
        ...fallbackModels,
      ]);
      const imageList = mergeModels(
        data.image_models || [],
        fallbackImageModels,
      ).filter(isImageModel);
      setModels(list);
      setImages(imageList);
      setProviders(data.providers || {});
      const preferred =
        data.default_model || nextChatModel("", "gemini-3.8-flash", list);
      const image =
        data.default_image_model || nextImageModel("", "", imageList);
      if (preferred) {
        setDefaultModel(preferred);
        if (!selectionTouched.current) {
          setModel(preferred);
          setModelSection(sectionForModel(preferred));
          if (!isImageModel(preferred)) lastChat.current = preferred;
        }
      }
      if (image) setDefaultImage(image);
    } catch {
      if (request === modelRequest.current) setCatalogueError(true);
    } finally {
      window.clearTimeout(timer);
      if (request === modelRequest.current) setModelLoading(false);
    }
  }, []);

  const loadProfile = useCallback(async () => {
    try {
      const response = await apiFetch("/api/personalization/");
      if (response.ok) {
        const data = await response.json();
        setProfile(data);
      }
    } catch {
      /* Personalization can be opened to retry. */
    }
  }, []);

  const openChat = useCallback(
    async (id: string, updateRoute = true) => {
      const request = ++openRequest.current;
      if (updateRoute) navigate(id);
      setView("chat");
      setMobileMenu(false);
      setError("");
      setMessages([]);
      setPrompt("");
      setFiles([]);
      try {
        const response = await apiFetch("/api/ai/conversations/" + id + "/");
        const data = await response.json();
        if (request !== openRequest.current) return;
        if (!response.ok) throw new Error(friendly(data.error));
        setMessages(data.messages || []);
        if (data.model) {
          selectionTouched.current = true;
          const item = modelFromId(data.model);
          if (item) setModels((current) => mergeModels([item], current));
          setModel(data.model);
          setModelSection(sectionForModel(data.model));
          if (!isImageModel(data.model)) lastChat.current = data.model;
        }
      } catch (err) {
        if (request === openRequest.current)
          setError(err instanceof Error ? err.message : "گفتگو بارگذاری نشد.");
      }
    },
    [navigate],
  );

  useEffect(() => {
    const timer = window.setTimeout(() => void checkSession(), 0);
    return () => window.clearTimeout(timer);
  }, [checkSession]);
  useEffect(() => {
    if (!authUser) return;
    const timer = window.setTimeout(() => {
      void refresh();
      void loadModels();
      void loadProfile();
      if (currentRef.current) void openChat(currentRef.current, false);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [authUser, refresh, loadModels, loadProfile, openChat]);
  useEffect(() => {
    const onToast = (event: Event) => {
      const detail = (
        event as CustomEvent<{ message: string; kind?: ToastKind }>
      ).detail;
      setToast({ message: detail.message, kind: detail.kind || "success" });
    };
    window.addEventListener("spectra:toast", onToast);
    return () => window.removeEventListener("spectra:toast", onToast);
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 4200);
    return () => window.clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    if (textarea.current) {
      textarea.current.style.height = "auto";
      textarea.current.style.height =
        Math.min(textarea.current.scrollHeight, 140) + "px";
    }
  }, [prompt]);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);
  const login = async (event: FormEvent) => {
    event.preventDefault();
    if (authBusy) return;
    setAuthBusy(true);
    setAuthError("");
    try {
      const response = await apiFetch("/api/auth/login/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const data = await response.json();
      if (!response.ok) {
        if (data.error === "invalid_credentials")
          throw new Error("نام کاربری یا رمز عبور درست نیست.");
        if (data.error === "too_many_attempts" || data.error === "rate_limited")
          throw new Error("تلاش‌های زیادی انجام شده؛ کمی بعد دوباره تلاش کن.");
        throw new Error("ورود انجام نشد؛ دوباره تلاش کن.");
      }
      setAuthUser(data.username || username.trim());
      setPassword("");
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "ورود انجام نشد.");
    } finally {
      setAuthBusy(false);
    }
  };

  const logout = async () => {
    try {
      const response = await apiFetch("/api/auth/logout/", { method: "POST" });
      if (!response.ok) throw new Error("خروج انجام نشد.");
      epoch.current++;
      sendAbort.current?.abort();
      auditAbort.current?.abort();
      setAuthUser(null);
      setConversations([]);
      setMessages([]);
      setProfile(null);
      setModelOpen(false);
      setMobileMenu(false);
      setView("chat");
      navigate(null, true);
      notify("از حساب خارج شدی.", "info");
    } catch (err) {
      notify(err instanceof Error ? err.message : "خروج انجام نشد.", "error");
    }
  };

  const cancel = useCallback((id: string | null, audit = false) => {
    if (!id) return;
    void apiFetch("/api/ai/operations/" + id + "/cancel/", {
      method: "POST",
      keepalive: true,
    }).catch(() => {});
    if (audit)
      void apiFetch("/api/audits/" + id + "/cancel/", {
        method: "POST",
        keepalive: true,
      }).catch(() => {});
  }, []);
  const stop = useCallback(
    (showToast = true) => {
      if (sendAbort.current) {
        const id = sendOperation.current;
        sendAbort.current.abort();
        sendAbort.current = null;
        sendOperation.current = null;
        cancel(id);
        setMessages((current) =>
          current.filter(
            (message) =>
              message.role !== "assistant" ||
              message.text.trim() ||
              message.artifacts?.length,
          ),
        );
        setBusy(false);
      }
      if (auditAbort.current) {
        const id = auditOperation.current;
        auditAbort.current.abort();
        auditAbort.current = null;
        auditOperation.current = null;
        cancel(id, auditStage.current === "crawl");
        setAuditBusy(false);
        setAuditProgress(null);
      }
      if (showToast) notify("درخواست به دستور تو متوقف شد.", "info");
    },
    [cancel],
  );

  const newChat = useCallback(() => {
    stop(false);
    ++openRequest.current;
    navigate(null);
    setView("chat");
    setMessages([]);
    setPrompt("");
    setFiles([]);
    setError("");
    setMobileMenu(false);
    setMenuId(null);
    window.setTimeout(() => textarea.current?.focus(), 0);
  }, [navigate, stop]);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const target = event.target as HTMLElement;
      if (!modelWrap.current?.contains(target)) setModelOpen(false);
      if (!target.closest(".conversation-actions")) setMenuId(null);
    };
    const keyboard = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        newChat();
      }
      if (event.key === "Escape") {
        setModelOpen(false);
        setMenuId(null);
        setMobileMenu(false);
      }
    };
    const pop = () => {
      const id = chatIdFromPath(window.location.pathname);
      if (id) void openChat(id, false);
      else {
        setCurrent(null);
        currentRef.current = null;
        setMessages([]);
        setView("chat");
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", keyboard);
    window.addEventListener("popstate", pop);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", keyboard);
      window.removeEventListener("popstate", pop);
    };
  }, [openChat, newChat]);
  const chooseModel = (item: Model) => {
    selectionTouched.current = true;
    setModel(item.id);
    setModelSection(sectionForModel(item.id));
    if (!isImageModel(item)) lastChat.current = item.id;
    else setThinking(false);
    setModelOpen(false);
    if (currentRef.current)
      void apiFetch("/api/ai/conversations/" + currentRef.current + "/", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: item.id }),
      }).catch(() => {});
  };
  const toggleImage = () => {
    if (isImageModel(model)) {
      const next = nextChatModel(lastChat.current, defaultModel, models);
      if (next)
        chooseModel(
          models.find((item) => item.id === next) || modelFromId(next)!,
        );
    } else {
      const next = nextImageModel("", defaultImage, images);
      if (next)
        chooseModel(
          images.find((item) => item.id === next) || modelFromId(next)!,
        );
    }
  };
  const applyPrompt = (value: string) => {
    setView("chat");
    setPrompt(value);
    window.setTimeout(() => textarea.current?.focus(), 0);
  };
  const copy = async (text: string) => {
    try {
      if (navigator.clipboard?.writeText)
        await navigator.clipboard.writeText(text);
      else {
        const field = document.createElement("textarea");
        field.value = text;
        field.style.position = "fixed";
        field.style.opacity = "0";
        document.body.appendChild(field);
        field.select();
        const ok = document.execCommand("copy");
        field.remove();
        if (!ok) throw new Error("copy");
      }
      return true;
    } catch {
      notify("کپی انجام نشد.", "error");
      return false;
    }
  };

  const addFiles = (event: ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files || []);
    const allowed =
      /\.(png|jpe?g|webp|pdf|docx|xlsx|txt|md|csv|json|log|yaml|yml|xml|html|css|js|ts|py|sql)$/i;
    const valid = selected.filter((file) => allowed.test(file.name));
    if (valid.length !== selected.length)
      notify("بعضی فایل‌ها پشتیبانی نمی‌شوند.", "error");
    if (
      valid.some((file) => file.size > 20 * 1024 * 1024) ||
      files.reduce((sum, file) => sum + file.size, 0) +
        valid.reduce((sum, file) => sum + file.size, 0) >
        20 * 1024 * 1024
    ) {
      notify("حداکثر حجم مجموع فایل‌ها ۲۰ مگابایت است.", "error");
      event.target.value = "";
      return;
    }
    if (files.length + valid.length > 5)
      notify("حداکثر پنج فایل می‌توانی پیوست کنی.", "error");
    setFiles((current) => [...current, ...valid].slice(0, 5));
    event.target.value = "";
  };

  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    if (busy || auditBusy) {
      if (event) stop();
      return;
    }
    if (
      !files.length &&
      isWebsiteAnalysisRequest(prompt) &&
      !isImageModel(model)
    ) {
      void startAudit(websiteUrl(prompt));
      return;
    }
    if (!prompt.trim() && (!files.length || isImageModel(model))) return;
    const text = prompt.trim() || "فایل‌های پیوست‌شده را تحلیل کن.";
    const selectedFiles = [...files];
    const userId = uuid();
    const streamId = uuid();
    const controller = new AbortController();
    const activeEpoch = epoch.current;
    const active = () =>
      activeEpoch === epoch.current &&
      !controller.signal.aborted &&
      sendAbort.current === controller;
    sendAbort.current = controller;
    sendOperation.current = streamId;
    setBusy(true);
    setError("");
    setPrompt("");
    setFiles([]);
    setMessages((current) => [
      ...current,
      {
        id: userId,
        role: "user",
        text,
        files: selectedFiles.map((file) => file.name),
        created_at: new Date().toISOString(),
      },
    ]);
    const form = new FormData();
    form.append("prompt", text);
    form.append("model", model);
    form.append("mode", isImageModel(model) ? "image" : "chat");
    form.append("web_search", web);
    form.append("thinking_mode", thinking ? "true" : "false");
    form.append("operation_id", streamId);
    if (currentRef.current) form.append("conversation_id", currentRef.current);
    try {
      form.append(
        "timezone",
        Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
      );
    } catch {
      form.append("timezone", "UTC");
    }
    selectedFiles.forEach((file) => form.append("files", file));
    let started = false;
    try {
      const response = await apiFetch("/api/ai/chat/stream/", {
        method: "POST",
        body: form,
        signal: controller.signal,
      });
      if (!active()) return;
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || friendly(data.error));
      }
      if (
        !(response.headers.get("content-type") || "").includes(
          "text/event-stream",
        ) ||
        !response.body
      ) {
        const data = await response.json();
        if (data.conversation_id)
          navigate(
            data.conversation_id,
            !routeRef.current.startsWith("/chat/"),
          );
        setMessages((current) => [
          ...current,
          {
            id: data.message_id || streamId,
            role: "assistant",
            text: data.text || "",
            model: data.model,
            provider: data.provider,
            sources: data.sources,
            artifacts: data.artifacts,
          },
        ]);
        void refresh();
        return;
      }
      started = true;
      setMessages((current) => [
        ...current,
        {
          id: streamId,
          role: "assistant",
          text: "",
          model,
          thinking_mode: thinking,
          created_at: new Date().toISOString(),
        },
      ]);
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let streamed = "";
      let completed = false;
      const consume = (frame: string) => {
        if (!active()) return;
        const data = parseSseFrame(frame);
        if (!data) return;
        if (data.type === "start") {
          if (data.conversation_id)
            navigate(
              data.conversation_id,
              !routeRef.current.startsWith("/chat/"),
            );
          setMessages((current) =>
            current.map((message) =>
              message.id === streamId
                ? {
                    ...message,
                    thinking_mode: data.thinking_mode ?? message.thinking_mode,
                    search_info: data.searching
                      ? { state: "searching" }
                      : message.search_info,
                  }
                : message,
            ),
          );
        } else if (data.type === "sources")
          setMessages((current) =>
            current.map((message) =>
              message.id === streamId
                ? {
                    ...message,
                    sources: data.sources || [],
                    search_info: data.search_info || {},
                  }
                : message,
            ),
          );
        else if (data.type === "delta" || data.type === "replace") {
          streamed =
            data.type === "replace"
              ? data.text || ""
              : streamed + (data.text || "");
          setMessages((current) =>
            current.map((message) =>
              message.id === streamId
                ? { ...message, text: streamed }
                : message,
            ),
          );
        } else if (data.type === "artifacts")
          setMessages((current) =>
            current.map((message) =>
              message.id === streamId
                ? { ...message, artifacts: data.artifacts || [] }
                : message,
            ),
          );
        else if (data.type === "done") {
          completed = true;
          if (data.conversation_id)
            navigate(
              data.conversation_id,
              !routeRef.current.startsWith("/chat/"),
            );
          if (data.model) {
            const item = modelFromId(data.model);
            if (item) {
              if (isImageModel(item))
                setImages((current) => mergeModels([item], current));
              else setModels((current) => mergeModels([item], current));
            }
            setModel(data.model);
            setModelSection(sectionForModel(data.model));
            if (!isImageModel(data.model)) lastChat.current = data.model;
          }
          setMessages((current) =>
            current.map((message) =>
              message.id === streamId
                ? {
                    ...message,
                    id: data.message_id || streamId,
                    model: data.model || message.model,
                    provider: data.provider || message.provider,
                    created_at: data.created_at || message.created_at,
                    artifacts: data.artifacts || message.artifacts,
                    sources: data.sources || message.sources,
                    search_info: data.search_info || message.search_info,
                  }
                : message,
            ),
          );
          void refresh();
        } else if (data.type === "cancelled") {
          completed = true;
          setMessages((current) =>
            current.filter(
              (message) => message.id !== streamId || message.text.trim(),
            ),
          );
        } else if (data.type === "error") {
          if (data.conversation_id)
            navigate(
              data.conversation_id,
              !routeRef.current.startsWith("/chat/"),
            );
          throw new Error(data.message || "پاسخ هوش مصنوعی با خطا متوقف شد.");
        }
      };
      while (true) {
        const { value, done } = await reader.read();
        if (!active()) return;
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          if (frame.trim()) consume(frame);
        }
        if (done) break;
      }
      if (buffer.trim()) consume(buffer);
      if (!completed) throw new Error("پاسخ پیش از تکمیل متوقف شد.");
    } catch (err) {
      if (!active()) return;
      setError(err instanceof Error ? err.message : "ارسال پیام ناموفق بود.");
      setMessages((current) =>
        current.filter(
          (message) => message.id !== streamId || message.text.trim(),
        ),
      );
      if (!started) {
        setMessages((current) =>
          current.filter((message) => message.id !== userId),
        );
        setPrompt(text);
        setFiles(selectedFiles);
      }
    } finally {
      if (sendAbort.current === controller) {
        sendAbort.current = null;
        sendOperation.current = null;
        setBusy(false);
      }
    }
  };

  const saveAuditChat = async (
    audit: any,
    report: any,
    selected: string,
    signal?: AbortSignal,
  ) => {
    const response = await apiFetch("/api/ai/conversations/from-audit/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        audit_id: audit.id,
        summary: buildAuditMarkdown(audit, report),
        model: report.model || selected,
        operation_id: audit.id,
      }),
      signal,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(friendly(data.error));
    navigate(data.conversation_id);
    setMessages(data.messages || []);
    setView("chat");
    setTool(null);
    void refresh();
    return data;
  };
  const startAudit = async (raw: string) => {
    const target = websiteUrl(raw);
    if (!target) {
      setError("لینک معتبر وب‌سایت را وارد کن.");
      return;
    }
    if (busy || auditBusy) return;
    const selected = isImageModel(model)
      ? lastChat.current || defaultModel
      : model || defaultModel;
    const controller = new AbortController();
    const id = uuid();
    const activeEpoch = epoch.current;
    auditAbort.current = controller;
    auditOperation.current = id;
    auditStage.current = "crawl";
    setAuditBusy(true);
    setError("");
    setAuditProgress({ percent: 1, message: "در حال آماده‌سازی بررسی سایت" });
    const active = () =>
      activeEpoch === epoch.current &&
      !controller.signal.aborted &&
      auditAbort.current === controller;
    try {
      const response = await apiFetch("/api/audits/crawl/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: target,
          max_pages: 250,
          model: selected,
          operation_id: id,
        }),
        signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(friendly(data.error));
      if (!active()) return;
      let audit = data;
      const deadline = Date.now() + 25 * 60 * 1000;
      while (audit.status === "running") {
        if (Date.now() > deadline)
          throw new Error(
            "زمان بررسی سایت تمام شد؛ از گزارش‌های ذخیره‌شده پیگیری کن.",
          );
        const progress = audit.progress || {};
        setAuditProgress({
          percent: Math.max(1, Math.min(86, Number(progress.percent) || 1)),
          message: progress.message || "در حال بررسی صفحات سایت",
          pages_completed: progress.pages_completed,
          pages_total: progress.pages_total,
        });
        await delay(850, controller.signal);
        const next = await apiFetch("/api/audits/" + data.id + "/", {
          signal: controller.signal,
        });
        audit = await next.json();
        if (!next.ok) throw new Error(friendly(audit.error));
        if (!active()) return;
      }
      if (audit.status !== "completed")
        throw new Error(
          friendly(
            audit.error_code || audit.progress?.error_code,
            audit.progress?.message || "بررسی سایت کامل نشد.",
          ),
        );
      const pages = audit.result?.crawl?.pages_inspected ?? 0;
      setAuditProgress({
        percent: 90,
        message: "بررسی فنی تکمیل شد؛ در حال آماده‌سازی گزارش",
        pages_completed: pages,
        pages_total: audit.progress?.pages_total,
      });
      auditStage.current = "ai";
      let report = audit.result?.ai_analysis;
      if (!report) {
        const analysis = await apiFetch(
          "/api/audits/" + audit.id + "/analyze/",
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ model: selected, operation_id: audit.id }),
            signal: controller.signal,
          },
        );
        const parsed = await analysis.json().catch(() => ({}));
        if (analysis.ok) report = parsed;
        else if (analysis.status === 503 || analysis.status === 502) {
          report = technicalReport(audit);
          notify("گزارش فنی آماده شد؛ تحلیل هوش مصنوعی در دسترس نبود.", "info");
        } else throw new Error(friendly(parsed.error));
      }
      if (!active()) return;
      await saveAuditChat(
        audit,
        report || technicalReport(audit),
        selected,
        controller.signal,
      );
      setQuickUrl("");
      setPrompt("");
      setAuditProgress({
        percent: 100,
        message: "گزارش آماده و ذخیره شد",
        pages_completed: pages,
        pages_total: audit.progress?.pages_total,
      });
      notify("گزارش بررسی سایت ذخیره شد.");
    } catch (err) {
      if (active())
        setError(err instanceof Error ? err.message : "بررسی سایت ناموفق بود.");
    } finally {
      if (auditAbort.current === controller) {
        auditAbort.current = null;
        auditOperation.current = null;
        setAuditBusy(false);
        setAuditProgress(null);
      }
    }
  };
  const reopenAudit = async (id: string) => {
    try {
      const response = await apiFetch("/api/audits/" + id + "/");
      const data = await response.json();
      if (!response.ok) throw new Error(friendly(data.error));
      if (data.result?.conversation_id) {
        setTool(null);
        await openChat(data.result.conversation_id);
        return;
      }
      if (data.status !== "completed")
        throw new Error("این گزارش هنوز تکمیل نشده است.");
      await saveAuditChat(
        data,
        data.result?.ai_analysis || technicalReport(data),
        model,
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : "گزارش باز نشد.", "error");
    }
  };

  const conversationAction = async (
    id: string,
    action: "pin" | "rename" | "delete",
  ) => {
    setMenuId(null);
    if (action === "rename") {
      const item = conversations.find((value) => value.id === id);
      setRenameId(id);
      setRenameTitle(item?.title || "");
      return;
    }
    if (action === "delete") {
      setDeleteId(id);
      return;
    }
    const item = conversations.find((value) => value.id === id);
    if (!item) return;
    try {
      const response = await apiFetch("/api/ai/conversations/" + id + "/", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pinned: !item.pinned }),
      });
      if (!response.ok) throw new Error("تغییر وضعیت سنجاق انجام نشد.");
      void refresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : "تغییر انجام نشد.", "error");
    }
  };
  const rename = async (event: FormEvent) => {
    event.preventDefault();
    if (!renameId || !renameTitle.trim()) return;
    setHistoryBusy(true);
    try {
      const response = await apiFetch(
        "/api/ai/conversations/" + renameId + "/",
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: renameTitle.trim() }),
        },
      );
      if (!response.ok) throw new Error("تغییر نام انجام نشد.");
      setRenameId(null);
      void refresh();
      notify("نام گفتگو تغییر کرد.");
    } catch (err) {
      notify(
        err instanceof Error ? err.message : "تغییر نام انجام نشد.",
        "error",
      );
    } finally {
      setHistoryBusy(false);
    }
  };
  const removeConversation = async () => {
    if (!deleteId) return;
    setHistoryBusy(true);
    try {
      const response = await apiFetch(
        "/api/ai/conversations/" + deleteId + "/",
        { method: "DELETE" },
      );
      if (!response.ok) throw new Error("حذف گفتگو انجام نشد.");
      if (currentRef.current === deleteId) newChat();
      setDeleteId(null);
      void refresh();
      notify("گفتگو حذف شد.");
    } catch (err) {
      notify(
        err instanceof Error ? err.message : "حذف گفتگو انجام نشد.",
        "error",
      );
    } finally {
      setHistoryBusy(false);
    }
  };

  const imageMode = isImageModel(model);
  const thinkingAvailable =
    !imageMode &&
    models.some(
      (item) => item.id === model && item.thinking_supported === true,
    );
  const filtered = conversations.filter((item) =>
    item.title.toLowerCase().includes(conversationSearch.toLowerCase()),
  );
  const visibleName = profile?.display_name || authUser || "کاربر";
  const starter = [
    {
      icon: Globe2,
      title: "تحلیل وب‌سایت",
      description: "ساختار، تجربه کاربری و فرصت‌های بهبود",
      className: "violet",
    },
    {
      icon: Search,
      title: "جست‌وجوی وب",
      description: "اطلاعات تازه با لینک منابع عمومی",
      className: "blue",
    },
    {
      icon: Image,
      title: "تولید تصویر",
      description: "از ایده تا یک تصویر قابل دانلود",
      className: "pink",
    },
    {
      icon: FileText,
      title: "فایل و PDF",
      description: "بررسی فایل یا ساخت خروجی PDF",
      className: "green",
    },
  ];
  const handleStarter = (kind: string) => {
    if (kind === "violet") {
      document.querySelector<HTMLInputElement>(".quick-url input")?.focus();
      setQuickUrl("");
    } else if (kind === "blue") setTool("search");
    else if (kind === "pink") {
      if (!imageMode) toggleImage();
      applyPrompt("");
    } else setTool("files");
  };

  if (authLoading)
    return (
      <div className="auth-loading">
        <div className="loading-orb">
          <BrandMark />
        </div>
        <b>SPECTRA</b>
        <span>در حال آماده‌سازی فضای خصوصی تو…</span>
      </div>
    );
  if (!authUser)
    return (
      <div className="auth-screen" dir="rtl">
        <div className="auth-visual">
          <div className="auth-grid" />
          <div className="auth-orbit orbit-one" />
          <div className="auth-orbit orbit-two" />
          <div className="auth-visual-content">
            <div className="auth-brand">
              <BrandMark />
              <div>
                <b>
                  SPECTRA<span>.</span>
                </b>
                <small>VORNEX / PERSONAL AI</small>
              </div>
            </div>
            <h1>
              یک دستیار.
              <br />
              <em>برای دنیای تو.</em>
            </h1>
            <p>
              گفت‌وگو، تحقیق و ساختن؛ در یک فضای خصوصی که با تو بهتر می‌شود.
            </p>
            <div className="auth-pills">
              <span>
                <Sparkles size={16} /> هوشمند
              </span>
              <span>
                <ShieldCheck size={16} /> خصوصی
              </span>
              <span>
                <BrainCircuit size={16} /> شخصی
              </span>
            </div>
          </div>
          <div className="auth-visual-footer">
            <span>VORNEX / SPECTRA</span>
            <span>01 — YOUR PERSONAL WORKSPACE</span>
          </div>
        </div>
        <div className="auth-form-side">
          <div className="auth-mobile-brand">
            <BrandMark />
            <b>
              SPECTRA<span>.</span>
            </b>
          </div>
          <form className="auth-form" onSubmit={login}>
            <span className="eyebrow">
              <i /> PRIVATE ACCESS
            </span>
            <h2>خوش برگشتی.</h2>
            <p>برای ورود به فضای شخصی خودت، اطلاعات حساب را وارد کن.</p>
            {authError && (
              <div className="inline-error" role="alert">
                <span>{authError}</span>
                <button type="button" onClick={() => void checkSession()}>
                  تلاش دوباره
                </button>
              </div>
            )}
            <label className="field">
              <span>نام کاربری</span>
              <input
                autoComplete="username"
                dir="ltr"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                required
                placeholder="username"
              />
            </label>
            <label className="field">
              <span>رمز عبور</span>
              <div className="password-field">
                <input
                  autoComplete="current-password"
                  dir="ltr"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  required
                  placeholder="••••••••"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={
                    showPassword ? "پنهان کردن رمز عبور" : "نمایش رمز عبور"
                  }
                >
                  {showPassword ? "پنهان" : "نمایش"}
                </button>
              </div>
            </label>
            <button className="primary-button auth-submit" disabled={authBusy}>
              {authBusy ? (
                <LoaderCircle size={19} className="spin" />
              ) : (
                <ArrowLeft size={19} />
              )}{" "}
              {authBusy ? "در حال ورود…" : "ورود به SPECTRA"}
            </button>
            <small>
              <ShieldCheck size={15} /> ورود امن؛ فقط برای مالک فضای کاری.
            </small>
          </form>
          <div className="auth-copyright">
            © VORNEX SPECTRA · PRIVATE BY DESIGN
          </div>
        </div>
      </div>
    );

  return (
    <div className="shell" dir="rtl">
      {mobileMenu && (
        <button
          className="sidebar-backdrop"
          aria-label="بستن فهرست"
          onClick={() => setMobileMenu(false)}
        />
      )}
      <aside className={"sidebar " + (mobileMenu ? "is-open" : "")}>
        <div className="sidebar-brand">
          <div className="sidebar-logo">
            <BrandMark />
          </div>
          <div>
            <b>
              SPECTRA<span>.</span>
            </b>
            <small>VORNEX / PERSONAL AI</small>
          </div>
          <button
            className="icon-button mobile-close"
            type="button"
            aria-label="بستن فهرست"
            onClick={() => setMobileMenu(false)}
          >
            <X size={20} />
          </button>
        </div>
        <button className="new-chat" type="button" onClick={newChat}>
          <Plus size={20} />
          <span>گفتگوی جدید</span>
          <kbd>⌘ K</kbd>
        </button>
        <div className="nav-label">
          فضای کاری <i>01</i>
        </div>
        <nav className="primary-nav" aria-label="فضای کاری">
          <button
            type="button"
            className={view === "chat" ? "active" : ""}
            onClick={() => {
              setView("chat");
              setMobileMenu(false);
            }}
          >
            <MessageSquare size={19} />
            <span>دستیار هوشمند</span>
            <ChevronLeft size={17} />
          </button>
          <button
            type="button"
            className={view === "personalization" ? "active" : ""}
            onClick={() => {
              setView("personalization");
              setMobileMenu(false);
            }}
          >
            <Settings2 size={19} />
            <span>شخصی‌سازی</span>
            <ChevronLeft size={17} />
          </button>
        </nav>
        <div className="nav-label history-label">
          <span>گفتگوهای اخیر</span>
          <span>{conversations.length.toLocaleString("fa-IR")}</span>
        </div>
        <label className="history-search">
          <Search size={17} />
          <input
            dir="auto"
            placeholder="جست‌وجو در گفتگوها"
            aria-label="جست‌وجو در گفتگوها"
            value={conversationSearch}
            onChange={(event) => setConversationSearch(event.target.value)}
          />
          {conversationSearch && (
            <button
              type="button"
              aria-label="پاک کردن جست‌وجو"
              onClick={() => setConversationSearch("")}
            >
              <X size={15} />
            </button>
          )}
        </label>
        <div className="conversation-list">
          {filtered.length ? (
            filtered.map((item) => (
              <div
                className={
                  "conversation-row " + (current === item.id ? "selected" : "")
                }
                key={item.id}
              >
                <button
                  type="button"
                  className="conversation-main"
                  onClick={() => {
                    stop(false);
                    void openChat(item.id);
                  }}
                >
                  <MessageSquare size={17} />
                  <span>{item.title}</span>
                  {item.pinned && <Pin size={14} />}
                </button>
                <div className="conversation-actions">
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={"گزینه‌های " + item.title}
                    onClick={() =>
                      setMenuId((value) => (value === item.id ? null : item.id))
                    }
                  >
                    <MoreHorizontal size={19} />
                  </button>
                  {menuId === item.id && (
                    <div className="conversation-menu">
                      <button
                        type="button"
                        onClick={() =>
                          void conversationAction(item.id, "rename")
                        }
                      >
                        <Pencil size={15} /> تغییر نام
                      </button>
                      <button
                        type="button"
                        onClick={() => void conversationAction(item.id, "pin")}
                      >
                        <Pin size={15} />{" "}
                        {item.pinned ? "برداشتن سنجاق" : "سنجاق کردن"}
                      </button>
                      <button
                        type="button"
                        className="danger"
                        onClick={() =>
                          void conversationAction(item.id, "delete")
                        }
                      >
                        <Trash2 size={15} /> حذف گفتگو
                      </button>
                    </div>
                  )}
                </div>
              </div>
            ))
          ) : (
            <div className="history-empty">
              <MessageSquare size={19} />
              <span>
                {conversationSearch
                  ? "گفتگویی پیدا نشد."
                  : "گفتگوهای تو اینجا می‌مانند."}
              </span>
            </div>
          )}
        </div>
        <div className="sidebar-bottom">
          <div className="privacy-card">
            <ShieldCheck size={21} />
            <div>
              <b>فقط برای تو</b>
              <small>گفتگوها و اطلاعاتت خصوصی‌اند.</small>
            </div>
          </div>
          <div className="profile-footer-user">
            <div className="user-avatar">
              {visibleName.slice(0, 1).toUpperCase()}
            </div>
            <div>
              <b>{visibleName}</b>
              <small>مالک فضای کاری</small>
            </div>
            <button
              type="button"
              className="icon-button"
              aria-label="خروج از حساب"
              onClick={() => void logout()}
            >
              <LogOut size={19} />
            </button>
          </div>
        </div>
      </aside>
      <main className="main-panel">
        <header className="topbar">
          <div className="breadcrumbs">
            <button
              type="button"
              className="icon-button mobile-toggle"
              aria-label="باز کردن فهرست"
              onClick={() => setMobileMenu(true)}
            >
              <Menu size={22} />
            </button>
            <span>فضای کاری</span>
            <ChevronLeft size={15} />
            <b>{view === "personalization" ? "شخصی‌سازی" : "دستیار هوشمند"}</b>
          </div>
          <div className="top-actions">
            <button
              type="button"
              className="top-action"
              onClick={() => setTool("history")}
            >
              <History size={18} />
              <span>گزارش‌های سایت</span>
            </button>
            <button
              type="button"
              className="icon-button"
              aria-label="راهنمای ابزارها"
              onClick={() => setTool("help")}
            >
              <CircleHelp size={20} />
            </button>
            <span className="private-badge">
              <i /> فضای خصوصی
            </span>
          </div>
        </header>
        {view === "personalization" ? (
          <div className="personalization-scroll">
            <Personalization
              onBack={() => setView("chat")}
              onSaved={(value) => setProfile(value)}
            />
          </div>
        ) : (
          <>
            <section
              className={
                "chat-scroll " + (messages.length ? "has-messages" : "")
              }
              aria-label="گفتگو"
            >
              {auditBusy && auditProgress && (
                <div className="audit-progress" role="status">
                  <div>
                    <LoaderCircle size={20} className="spin" />
                    <span>{auditProgress.message}</span>
                    <b>{auditProgress.percent}%</b>
                  </div>
                  <div className="audit-progress-track">
                    <i style={{ width: auditProgress.percent + "%" }} />
                  </div>
                  <small>
                    {auditProgress.pages_completed !== undefined
                      ? `${auditProgress.pages_completed} صفحه بررسی شد`
                      : "در حال آماده‌سازی"}
                  </small>
                </div>
              )}
              {!messages.length ? (
                <div className="welcome">
                  <div className="welcome-orb">
                    <div className="orb-ring" />
                    <div className="orb-core">
                      <BrandMark />
                    </div>
                    <i className="orb-star star-one" />
                    <i className="orb-star star-two" />
                  </div>
                  <div className="welcome-kicker">
                    <i /> YOUR PERSONAL AI WORKSPACE
                  </div>
                  <h1>
                    فقط بگو؛ <em>بقیه‌اش با من.</em>
                  </h1>
                  <p>
                    سلام
                    {profile?.display_name ? ` ${profile.display_name}` : ""}؛
                    برای فکر کردن، تحقیق و ساختن کنارت هستم.
                    <br className="desktop-break" /> از یک سؤال ساده تا یک
                    پروژهٔ کامل.
                  </p>
                  <div className="starter-grid">
                    {starter.map((item) => (
                      <button
                        type="button"
                        className={"starter-card " + item.className}
                        key={item.title}
                        onClick={() => handleStarter(item.className)}
                      >
                        <span className="starter-icon">
                          <item.icon size={23} />
                        </span>
                        <span>
                          <b>{item.title}</b>
                          <small>{item.description}</small>
                        </span>
                        <ArrowUpRight size={18} />
                      </button>
                    ))}
                  </div>
                  <form
                    className="quick-url"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void startAudit(quickUrl);
                    }}
                  >
                    <div>
                      <span>
                        <Link2 size={19} />
                      </span>
                      <input
                        dir="ltr"
                        aria-label="آدرس وب‌سایت"
                        placeholder="https://your-website.com"
                        value={quickUrl}
                        onChange={(event) => setQuickUrl(event.target.value)}
                      />
                    </div>
                    <button
                      type="submit"
                      disabled={busy || auditBusy || !websiteUrl(quickUrl)}
                    >
                      تحلیل سایت <ArrowLeft size={17} />
                    </button>
                  </form>
                  <div className="welcome-note">
                    <ShieldCheck size={15} /> ابزارها فقط وقتی خودت بخواهی
                    استفاده می‌شوند.
                  </div>
                </div>
              ) : (
                <div className="conversation">
                  <div className="conversation-title">
                    <span>
                      <MessageSquare size={18} /> گفتگوی جاری
                    </span>
                    <button type="button" onClick={newChat}>
                      <Plus size={17} /> گفتگوی جدید
                    </button>
                  </div>
                  {messages.map((message) => (
                    <ChatMessage
                      key={message.id}
                      message={message}
                      onCopy={copy}
                    />
                  ))}
                  <div ref={bottom} />
                </div>
              )}
            </section>
            <footer className="composer-area">
              <div className="composer-inner">
                {error && (
                  <div className="inline-error composer-error" role="alert">
                    <span>{error}</span>
                    <button
                      type="button"
                      onClick={() => setError("")}
                      aria-label="بستن خطا"
                    >
                      <X size={17} />
                    </button>
                  </div>
                )}
                {files.length > 0 && (
                  <div className="file-queue">
                    {files.map((file, index) => (
                      <span key={file.name + index}>
                        <FileText size={15} />
                        {file.name}
                        <button
                          type="button"
                          aria-label={"حذف " + file.name}
                          onClick={() =>
                            setFiles((current) =>
                              current.filter((_, item) => item !== index),
                            )
                          }
                        >
                          <X size={14} />
                        </button>
                      </span>
                    ))}
                  </div>
                )}
                <form
                  className={"composer " + (busy || auditBusy ? "is-busy" : "")}
                  onSubmit={send}
                >
                  <div className="composer-input">
                    <textarea
                      ref={textarea}
                      dir="auto"
                      aria-label={imageMode ? "توضیح تصویر" : "پیام به SPECTRA"}
                      rows={1}
                      maxLength={20000}
                      placeholder={
                        imageMode
                          ? "تصویری را که می‌خواهی بسازی توصیف کن…"
                          : "هر چیزی در ذهن داری بنویس…"
                      }
                      value={prompt}
                      onChange={(event) => setPrompt(event.target.value)}
                      onKeyDown={(event) => {
                        if (
                          event.key === "Enter" &&
                          !event.shiftKey &&
                          !event.nativeEvent.isComposing
                        ) {
                          event.preventDefault();
                          void send();
                        }
                      }}
                    />
                  </div>
                  <div className="composer-toolbar">
                    <div className="composer-tools">
                      <input
                        ref={fileInput}
                        type="file"
                        multiple
                        hidden
                        accept=".png,.jpg,.jpeg,.webp,.pdf,.docx,.xlsx,.txt,.md,.csv,.json,.log,.yaml,.yml,.xml,.html,.css,.js,.ts,.py,.sql"
                        onChange={addFiles}
                      />
                      <button
                        type="button"
                        className="icon-button attach"
                        aria-label="افزودن فایل"
                        title="افزودن فایل"
                        onClick={() => fileInput.current?.click()}
                      >
                        <Paperclip size={20} />
                      </button>
                      <div ref={modelWrap}>
                        <ModelPicker
                          open={modelOpen}
                          busy={busy || auditBusy}
                          model={model}
                          models={models}
                          imageModels={images}
                          section={modelSection}
                          loading={modelLoading}
                          catalogueError={catalogueError}
                          providers={providers}
                          menuRef={modelMenu}
                          onToggle={() => {
                            if (!modelOpen)
                              setModelSection(sectionForModel(model));
                            setModelOpen((value) => !value);
                          }}
                          onClose={() => setModelOpen(false)}
                          onSection={setModelSection}
                          onChoose={chooseModel}
                          onRetry={() => void loadModels()}
                        />
                      </div>
                    </div>
                    <div className="composer-options">
                      <button
                        type="button"
                        className={
                          "tool-toggle " + (web === "on" ? "active" : "")
                        }
                        aria-pressed={web === "on"}
                        title="وب: خودکار، روشن یا خاموش"
                        onClick={() =>
                          setWeb((value) =>
                            value === "auto"
                              ? "on"
                              : value === "on"
                                ? "off"
                                : "auto",
                          )
                        }
                      >
                        <Globe2 size={17} />
                        <span>
                          {web === "on"
                            ? "وب روشن"
                            : web === "off"
                              ? "وب خاموش"
                              : "وب: خودکار"}
                        </span>
                      </button>
                      <button
                        type="button"
                        className={"tool-toggle " + (thinking ? "active" : "")}
                        aria-pressed={thinking}
                        aria-label="حالت Think"
                        title={
                          thinkingAvailable
                            ? "فکر عمیق‌تر"
                            : "این مدل از Think پشتیبانی نمی‌کند"
                        }
                        disabled={!thinkingAvailable || busy || auditBusy}
                        onClick={() => setThinking((value) => !value)}
                      >
                        <BrainCircuit size={18} />
                        <span>Think</span>
                      </button>
                      <button
                        type="button"
                        className={
                          "tool-toggle image-toggle " +
                          (imageMode ? "active" : "")
                        }
                        aria-pressed={imageMode}
                        title="تولید تصویر"
                        onClick={toggleImage}
                      >
                        <Image size={18} />
                        <span>تصویر</span>
                      </button>
                      <button
                        type="submit"
                        className={
                          "send-button " + (busy || auditBusy ? "stop" : "")
                        }
                        aria-label={busy || auditBusy ? "توقف" : "ارسال پیام"}
                        title={busy || auditBusy ? "توقف" : "ارسال پیام"}
                        disabled={
                          !busy &&
                          !auditBusy &&
                          ((!prompt.trim() && !files.length) ||
                            (imageMode && !prompt.trim()))
                        }
                      >
                        {busy || auditBusy ? (
                          <Square size={19} />
                        ) : (
                          <Zap size={21} fill="currentColor" />
                        )}
                      </button>
                    </div>
                  </div>
                </form>
                <div className="composer-foot">
                  <span>Enter برای ارسال · Shift + Enter برای خط جدید</span>
                  <span>
                    SPECTRA ممکن است اشتباه کند؛ اطلاعات مهم را بررسی کن.
                  </span>
                </div>
              </div>
            </footer>
          </>
        )}
      </main>
      {tool === "search" && (
        <SearchTool
          onClose={() => setTool(null)}
          onUseUrl={(url) => {
            setTool(null);
            setView("chat");
            void startAudit(url);
          }}
        />
      )}{" "}
      {tool === "history" && (
        <AuditHistory
          onClose={() => setTool(null)}
          onOpen={(id) => void reopenAudit(id)}
        />
      )}{" "}
      {tool === "help" && <HelpTool onClose={() => setTool(null)} />}{" "}
      {tool === "files" && (
        <FilesTool
          onClose={() => setTool(null)}
          onUpload={() => {
            setTool(null);
            setView("chat");
            window.setTimeout(() => fileInput.current?.click(), 0);
          }}
          onPdf={() => {
            setTool(null);
            applyPrompt("یک فایل PDF بساز: ");
          }}
        />
      )}
      {renameId && (
        <Modal title="تغییر نام گفتگو" onClose={() => setRenameId(null)}>
          <form className="modal-form" onSubmit={rename}>
            <label className="field">
              <span>نام گفتگو</span>
              <input
                data-autofocus
                value={renameTitle}
                maxLength={180}
                onChange={(event) => setRenameTitle(event.target.value)}
                required
              />
            </label>
            <button
              className="primary-button"
              disabled={historyBusy || !renameTitle.trim()}
            >
              {historyBusy ? "در حال ذخیره…" : "ذخیره نام"}
            </button>
          </form>
        </Modal>
      )}
      {deleteId && (
        <Modal
          title="گفتگو حذف شود؟"
          subtitle="این گفتگو و پیام‌های آن حذف می‌شوند؛ این کار قابل برگشت نیست."
          onClose={() => setDeleteId(null)}
        >
          <div className="modal-actions">
            <button type="button" onClick={() => setDeleteId(null)}>
              انصراف
            </button>
            <button
              type="button"
              className="danger"
              disabled={historyBusy}
              onClick={() => void removeConversation()}
            >
              حذف گفتگو
            </button>
          </div>
        </Modal>
      )}
      {toast && (
        <div className={"toast " + toast.kind} role="status" aria-live="polite">
          <span>
            {toast.kind === "success" ? (
              <Check size={18} />
            ) : toast.kind === "error" ? (
              <X size={18} />
            ) : (
              <CircleHelp size={18} />
            )}
          </span>
          <p>{toast.message}</p>
          <button
            type="button"
            aria-label="بستن پیام"
            onClick={() => setToast(null)}
          >
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  );
}
