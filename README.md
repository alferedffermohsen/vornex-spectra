# VORNEX SPECTRA

Private, owner-operated AI execution workspace for VORNEX international client acquisition. SPECTRA is not a public SaaS and is not intended to be merely a chatbot.

## What is implemented

- Django 5.2–6.x / Django REST Framework backend (version range is defined in `requirements.txt`).
- React 19 / TypeScript / Vite frontend.
- Owner login/logout with CSRF-protected session requests and login throttling.
- Gemini, OpenAI and Grok/xAI chat gateways. Live model catalogues are preferred; known Grok models remain selectable when the backend key is configured but the catalogue is temporarily unavailable. The UI reports provider-specific catalogue status without exposing keys.
- Persisted conversations, per-conversation model selection, streaming responses, rolling summaries, and private attachments scoped to their originating conversation. The current UTC/local clock and participant/model history are passed across model switches within the same conversation.
- Public web search with source links and optional Brave/Tavily API keys; DuckDuckGo and Bing are attempted when keys are absent. Search failures are explicit and never presented as verified browsing.
- Prospect CRM with evidence, findings, company intelligence, outreach drafts, interactions, outcomes, and controlled CSV import.
- Opt-in AI-assisted company-intelligence extraction. Suggestions require selected evidence, quote grounding, and owner review before saving.
- Passive Playwright website inspection, bounded same-host crawling (up to 5,000 pages per run), robots/sitemap-aware URL handling, selected SEO/accessibility/performance signals, private screenshots, and HTML/JSON/Markdown report exports.
- Assistant-first website review: enter a URL directly on the home screen or in chat; SPECTRA performs a bounded crawl, captures visible page context, and returns quote-grounded company context, ranked opportunities, effort estimates, and practical next actions.
- Owner-scoped saved audit history; previous reports reopen without rescanning. HTML/Markdown exports include both technical findings and persisted AI business analysis.
- Explicit, deterministic Opportunity Score v1. This is a technical-opportunity prioritization heuristic, not a probability of sale.
- Owner Profile Memory, editable Strategy Memory, and descriptive Outcome Analytics.
- Responsive, brighter navy workspace with mint and blue accents, RTL/LTR support, contextual Persian help, and accessible top-edge notifications.

## Current limitations

- Lead discovery remains controlled/manual through CSV intake and owner-directed source review. No unattended LinkedIn scraping or third-party crawling.
- Website analysis is bounded and passive; it is not a penetration test, full Lighthouse run, or complete WCAG conformance audit.
- Model access depends on backend API keys, provider catalogues and quotas. Catalogue listing does not guarantee generation access or a free tier. Known candidates are selectable, but a missing key or an upstream error is reported explicitly. Claude, DeepSeek and Groq are not connected; explicit image generation is available through Gemini, OpenAI and xAI when configured.
- Outreach is draft-only; SPECTRA does not send messages.
- Outcome analytics are descriptive, not causal or predictive.
- The owner profile's suggested values remain a draft until the owner reviews, saves, and confirms them. Profile editing and manual Strategy Memory are optional secondary workflows.
- Production hosting and secrets are managed separately; local tests do not verify live provider credentials, billing or production availability.

## Stack

- Backend: Python 3.12 configured; Django 5.2–6.x, Django REST Framework.
- Frontend: React 19, TypeScript, Vite 8.
- Browser automation: Playwright.
- Local database: SQLite.
- Production database: PostgreSQL required by non-debug settings.
- AI: Google Gemini API (default model gemini-3.8-flash), optional OpenAI API and optional Grok/xAI API. xAI defaults to grok-4.7 when XAI_MODEL is empty; set XAI_API_KEY only in the backend.

## Local development

1. Create a local .env file from .env.example.
2. Keep GEMINI_API_KEY and optional OPENAI_API_KEY / XAI_API_KEY only in the backend environment; never put them in frontend variables, Git, screenshots, or chat. XAI_MODEL is optional and defaults to grok-4.7. Optional BRAVE_SEARCH_API_KEY or TAVILY_API_KEY can improve web-search reliability; public fallback is attempted when absent.
3. Install backend requirements and frontend dependencies.
4. Apply migrations and create the private owner account with Django createsuperuser.
5. Start Django and Vite development servers.

The local development URLs are http://127.0.0.1:8000/ and http://127.0.0.1:5173/.

## Verification

- Backend: `python manage.py test core --noinput` and `python manage.py makemigrations --check --dry-run`.
- Frontend: `cd frontend && npm test && npm run build && npm run lint`.
- The frontend bundles its fonts locally; it does not require Google Fonts at runtime.

## Documentation

- [Current project status](PROJECT_STATUS.md)
- [Product charter](docs/PRODUCT_CHARTER.md)
- [Architecture](docs/ARCHITECTURE.md)
- [AI analysis workflow and guardrails](docs/AI_ANALYSIS.md)
- [Opportunity Score methodology](docs/OPPORTUNITY_SCORING.md)
- [Deployment readiness and release gates](docs/DEPLOYMENT_READINESS.md)

## Deployment status

Production hosting, domains, TLS/reverse-proxy topology, PostgreSQL, private file storage, backups, and exact CORS/CSRF origins are managed separately. Keep the existing deployment configuration and backend secrets unchanged unless an owner-approved deployment change is required. Non-debug settings fail closed unless PostgreSQL and its required connection settings are explicitly provided. Do not enable HSTS subdomain coverage or preload until every affected hostname is confirmed HTTPS-only.

No paid services, public release, outbound outreach, or external publishing should occur without explicit owner approval.


## Reliability and chat UX
Gemini transient 503/429 failures are retried with bounded backoff and an alternate Gemini model is attempted before an analysis request is marked unavailable. Website crawl results are persisted independently, so a temporary AI-provider outage does not erase the crawl and the analysis can be retried. The chat workspace uses a single centered audit-progress indicator and a responsive, wider conversation layout.


Crawler reliability: homepage inspection completion is independent of optional desktop/mobile screenshot capture. Screenshot capture failures are recorded without discarding valid page findings, and root-page failures preserve their specific diagnostic code/message.

Grok catalogue reliability: SPECTRA checks `/v1/models`, then the dedicated `/v1/language-models` and `/v1/image-generation-models` endpoints for any missing capability. It reports safe per-provider diagnostics and keeps known Grok candidates selectable when a backend key is present but catalogue access fails. It never exposes API keys or raw upstream error bodies.
