import { useEffect, useState, type FormEvent } from "react";
import {
  ArrowLeft,
  BrainCircuit,
  Check,
  ChevronDown,
  Fingerprint,
  LoaderCircle,
  Save,
  ShieldCheck,
  Sparkles,
  UserRound,
} from "lucide-react";
import { apiFetch } from "./api";
import { notify } from "./ui";

export type Profile = {
  exists?: boolean;
  confirmed?: boolean;
  display_name: string;
  about: string;
  goals: string;
  preferences: string;
  personal_notes: string[];
  memory_enabled: boolean;
  brand_name: string;
  services: string[];
  technical_stack: string[];
  preferred_work: string[];
  target_markets: string[];
  positioning: string;
  outreach_language: string;
  translation_language: string;
  communication_style: string;
  do_not_claim: string[];
};
const defaults: Profile = {
  display_name: "",
  about: "",
  goals: "",
  preferences: "",
  personal_notes: [],
  memory_enabled: true,
  brand_name: "VORNEX",
  services: [],
  technical_stack: [],
  preferred_work: [],
  target_markets: [],
  positioning: "",
  outreach_language: "en",
  translation_language: "fa",
  communication_style: "",
  do_not_claim: [],
};
const listKeys = [
  "services",
  "technical_stack",
  "preferred_work",
  "target_markets",
  "do_not_claim",
  "personal_notes",
] as const;
const lines = (value: string) =>
  value
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean);

export default function Personalization({
  onBack,
  onSaved,
}: {
  onBack: () => void;
  onSaved: (profile: Profile) => void;
}) {
  const [profile, setProfile] = useState<Profile>(defaults);
  const [lists, setLists] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [dirty, setDirty] = useState(false);
  const [tab, setTab] = useState<"personal" | "work" | "memory">("personal");
  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const response = await apiFetch("/api/personalization/");
      if (!response.ok)
        throw new Error("دریافت اطلاعات شخصی‌سازی ناموفق بود؛ دوباره تلاش کن.");
      const data = (await response.json()) as Profile;
      setProfile({ ...defaults, ...data });
      setLists(
        Object.fromEntries(
          listKeys.map((key) => [key, (data[key] || []).join("\n")]),
        ),
      );
      setDirty(false);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "ارتباط با سرور برقرار نشد.",
      );
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    const timer = window.setTimeout(() => void load(), 0);
    return () => window.clearTimeout(timer);
  }, []);
  const change = <K extends keyof Profile>(key: K, value: Profile[K]) => {
    setProfile((current) => ({ ...current, [key]: value }));
    setDirty(true);
  };
  const listChange = (key: (typeof listKeys)[number], value: string) => {
    setLists((current) => ({ ...current, [key]: value }));
    setDirty(true);
  };
  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      const payload = {
        ...profile,
        ...Object.fromEntries(
          listKeys.map((key) => [key, lines(lists[key] || "")]),
        ),
        confirm_profile: true,
      };
      const response = await apiFetch("/api/personalization/", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok)
        throw new Error(
          typeof data.error === "string"
            ? "ذخیره انجام نشد؛ مقدار فیلدها را بررسی کن."
            : "ذخیره انجام نشد؛ دوباره تلاش کن.",
        );
      const saved = { ...defaults, ...data } as Profile;
      setProfile(saved);
      setLists(
        Object.fromEntries(
          listKeys.map((key) => [key, (saved[key] || []).join("\n")]),
        ),
      );
      setDirty(false);
      onSaved(saved);
      notify("شخصی‌سازی ذخیره شد؛ دستیار از این اطلاعات استفاده می‌کند.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "ذخیره انجام نشد.");
    } finally {
      setSaving(false);
    }
  };
  const field = (
    key:
      | "display_name"
      | "about"
      | "goals"
      | "preferences"
      | "brand_name"
      | "positioning"
      | "communication_style",
    label: string,
    placeholder: string,
    multiline = false,
    max = 4000,
  ) => (
    <label className="field">
      <span>{label}</span>
      {multiline ? (
        <textarea
          dir="auto"
          rows={4}
          value={profile[key]}
          maxLength={max}
          placeholder={placeholder}
          onChange={(event) => change(key, event.target.value)}
        />
      ) : (
        <input
          dir="auto"
          value={profile[key]}
          maxLength={max}
          placeholder={placeholder}
          onChange={(event) => change(key, event.target.value)}
        />
      )}
    </label>
  );
  const list = (
    key: (typeof listKeys)[number],
    label: string,
    placeholder: string,
    rows = 4,
  ) => (
    <label className="field">
      <span>{label}</span>
      <textarea
        dir="auto"
        rows={rows}
        value={lists[key] || ""}
        placeholder={placeholder}
        onChange={(event) => listChange(key, event.target.value)}
      />
      <small>هر مورد را در یک خط بنویس.</small>
    </label>
  );
  return (
    <div className="personalization-page" dir="rtl">
      <div className="page-top">
        <button className="text-button" type="button" onClick={onBack}>
          <ArrowLeft size={18} /> بازگشت به دستیار
        </button>
        <span className="eyebrow">
          <i /> PERSONAL / 01
        </span>
      </div>
      <div className="personalization-title">
        <div className="section-icon">
          <Fingerprint size={28} />
        </div>
        <div>
          <h1>
            دستیارِ <em>خودت</em> بساز.
          </h1>
          <p>
            این اطلاعات فقط برای توست؛ SPECTRA با آن‌ها بهتر می‌فهمد چه می‌خواهی
            و چطور پاسخ بدهد.
          </p>
        </div>
      </div>
      {loading ? (
        <div className="panel-loading" role="status">
          <LoaderCircle size={25} className="spin" /> در حال دریافت اطلاعات…
        </div>
      ) : (
        <form onSubmit={save} className="personalization-form">
          {error && (
            <div className="inline-error" role="alert">
              <span>{error}</span>
              <button type="button" onClick={() => void load()}>
                تلاش دوباره
              </button>
            </div>
          )}
          <div
            className="profile-tabs"
            role="tablist"
            aria-label="بخش‌های شخصی‌سازی"
          >
            <button
              type="button"
              role="tab"
              aria-selected={tab === "personal"}
              onClick={() => setTab("personal")}
            >
              <UserRound size={17} /> دربارهٔ تو
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "work"}
              onClick={() => setTab("work")}
            >
              <Sparkles size={17} /> کار و مهارت‌ها
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "memory"}
              onClick={() => setTab("memory")}
            >
              <BrainCircuit size={17} /> یادداشت‌ها و حافظه
            </button>
          </div>
          {tab === "personal" && (
            <section className="profile-card" role="tabpanel">
              <div className="profile-card-heading">
                <div>
                  <h2>دربارهٔ تو</h2>
                  <p>برای شروع، فقط چیزی بنویس که دوست داری دستیار بداند.</p>
                </div>
                <UserRound size={23} />
              </div>
              <div className="field-grid">
                {field(
                  "display_name",
                  "چه صدایت کنم؟",
                  "نام یا لقبی که دوست داری",
                  false,
                  100,
                )}
                {field(
                  "communication_style",
                  "سبک پاسخ مورد علاقه",
                  "مثلاً کوتاه، صریح و دوستانه",
                  false,
                  120,
                )}
                {field(
                  "about",
                  "دربارهٔ خودت",
                  "علاقه‌ها، زمینهٔ فعالیت یا هر چیزی که کمک می‌کند بهتر بشناسمت…",
                  true,
                )}
                {field(
                  "goals",
                  "هدف‌ها و اولویت‌ها",
                  "الان روی چه چیزی کار می‌کنی؟",
                  true,
                )}
                {field(
                  "preferences",
                  "ترجیحات و محدودیت‌ها",
                  "مثلاً: پاسخ‌ها فارسی باشند؛ قبل از پیشنهاد، یک سؤال بپرس.",
                  true,
                )}
                <div className="privacy-card">
                  <ShieldCheck size={23} />
                  <div>
                    <b>فقط برای حساب تو</b>
                    <p>
                      این اطلاعات فقط در پاسخ‌های حساب خودت استفاده می‌شود؛ هیچ
                      کلید یا رمز عبوری اینجا وارد نکن.
                    </p>
                  </div>
                </div>
              </div>
            </section>
          )}
          {tab === "work" && (
            <section className="profile-card" role="tabpanel">
              <div className="profile-card-heading">
                <div>
                  <h2>کار و مهارت‌ها</h2>
                  <p>
                    اگر برای کار استفاده می‌کنی، زمینه و خدمات واقعی خودت را
                    مشخص کن.
                  </p>
                </div>
                <Sparkles size={23} />
              </div>
              <div className="field-grid">
                {field("brand_name", "نام برند", "VORNEX", false, 100)}
                <label className="field">
                  <span>زبان پاسخ‌های کاری</span>
                  <select
                    value={profile.outreach_language}
                    onChange={(event) =>
                      change("outreach_language", event.target.value)
                    }
                  >
                    <option value="fa">فارسی</option>
                    <option value="en">English</option>
                  </select>
                </label>
                {list(
                  "services",
                  "خدمات و توانایی‌ها",
                  "مثلاً طراحی وب‌سایت و توسعه React",
                )}
                {list(
                  "technical_stack",
                  "فناوری‌ها و ابزارها",
                  "مثلاً React، Django، TypeScript",
                )}
                {list(
                  "preferred_work",
                  "نوع پروژه‌های مورد علاقه",
                  "مثلاً ساخت وب‌سایت و ابزارهای داخلی",
                )}
                {list(
                  "target_markets",
                  "بازار یا مخاطب هدف",
                  "مثلاً مشتریان بین‌المللی",
                )}
                {field(
                  "positioning",
                  "ارزش پیشنهادی",
                  "چه چیزی در کار تو مهم یا متفاوت است؟",
                  true,
                  2000,
                )}
                {list(
                  "do_not_claim",
                  "چیزهایی که نباید ادعا یا انجام شود",
                  "مثلاً بدون تأیید من پیامی ارسال نکن",
                )}
              </div>
            </section>
          )}
          {tab === "memory" && (
            <section className="profile-card" role="tabpanel">
              <div className="profile-card-heading">
                <div>
                  <h2>یادداشت‌ها و حافظه</h2>
                  <p>
                    یادداشت‌های قبلی و اطلاعاتی که می‌خواهی بین گفتگوها بماند،
                    اینجاست.
                  </p>
                </div>
                <BrainCircuit size={23} />
              </div>
              <div className="memory-switch">
                <div>
                  <b>استفاده از اطلاعات شخصی در گفتگوها</b>
                  <p>اگر خاموش باشد، این اطلاعات به مدل ارسال نمی‌شود.</p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={profile.memory_enabled}
                  aria-label="استفاده از اطلاعات شخصی"
                  className={"switch " + (profile.memory_enabled ? "on" : "")}
                  onClick={() =>
                    change("memory_enabled", !profile.memory_enabled)
                  }
                >
                  <span />
                </button>
              </div>
              {list(
                "personal_notes",
                "یادداشت‌های دائمی",
                "یادداشت‌ها، تصمیم‌ها یا تجربه‌هایی که می‌خواهی دستیار به یاد داشته باشد…",
                9,
              )}
              <div className="memory-hint">
                <ChevronDown size={18} />
                <span>
                  یادداشت‌های قدیمی پس از انتقال اینجا قابل ویرایش یا حذف‌اند؛
                  اطلاعات هر گفتگو همچنان جداگانه می‌ماند.
                </span>
              </div>
            </section>
          )}
          <div className="profile-footer">
            <span>
              {dirty
                ? "تغییرات هنوز ذخیره نشده‌اند."
                : profile.confirmed
                  ? "این اطلاعات برای دستیار فعال است."
                  : "پس از ذخیره، اطلاعات برای دستیار فعال می‌شود."}
            </span>
            <button
              className="primary-button"
              disabled={saving || !profile.brand_name.trim()}
            >
              {saving ? (
                <LoaderCircle size={18} className="spin" />
              ) : (
                <Save size={18} />
              )}{" "}
              {saving ? "در حال ذخیره…" : "ذخیره و فعال‌سازی"}
            </button>
          </div>
          {profile.confirmed && (
            <div className="profile-confirmed">
              <Check size={16} /> فقط اطلاعاتی که خودت ثبت می‌کنی استفاده
              می‌شود.
            </div>
          )}
        </form>
      )}
    </div>
  );
}
