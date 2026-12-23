# VORNEX SPECTRA — Deployment Readiness

Status: **Not approved for public deployment**

This is an operational gate, not a deployment recipe. The hosting provider, public domain, TLS termination point, and reverse-proxy topology have not been selected. Do not copy example hostnames or enable HSTS blindly.

## Required decisions before deployment

- [ ] Select the hosting provider and region.
- [ ] Copy .env.production.example into the host environment and replace every placeholder with owner-controlled values.
- [ ] Confirm the public application domain and whether frontend/API share one origin.
- [ ] Confirm where TLS terminates (platform edge, reverse proxy, or Django-facing server).
- [ ] Confirm whether the reverse proxy forwards the original HTTPS scheme safely.
- [ ] Select managed PostgreSQL or an owner-controlled PostgreSQL instance.
- [ ] Decide private storage for attachments and audit screenshots, including backup and retention.
- [ ] Define a backup and restore procedure and test a restore before real prospect data is stored.
- [ ] Confirm provider privacy/retention terms before sending client or prospect data to Gemini.

A placeholder-only production environment template is provided in .env.production.example. It is not deployable as-is: replace all CHANGE_ME values in the host secret manager and confirm domain/TLS/database topology first.

## Required production environment

- DJANGO_DEBUG=false
- DJANGO_SECRET_KEY: newly generated high-entropy secret stored only in the host secret manager.
- DJANGO_ALLOWED_HOSTS: exact production hostnames, comma-separated.
- DATABASE_URL: required PostgreSQL connection URI from the managed Neon database; use Neon's pooled connection string with sslmode=require.
- CORS_ALLOWED_ORIGINS: exact frontend origins only; leave empty for same-origin deployment.
- CSRF_TRUSTED_ORIGINS: exact HTTPS origins that submit session-authenticated requests.
- DJANGO_SECURE_SSL_REDIRECT=true only after confirming proxy/TLS topology and health-check behavior.
- DJANGO_HSTS_SECONDS: enable progressively only after HTTPS is verified on every relevant hostname. Include subdomains/preload only when every affected subdomain is permanently HTTPS-capable.
- Gemini API key: server-side secret only. Never place it in frontend variables or source control.

## SPECTRA Cloudflare Pages + EthioDeploy routing

- Cloudflare Pages: set the root directory to `frontend`, build command to `npm ci && npm run build`, and output directory to `dist`. The build copies `public/_worker.js` to the output; it proxies `/api/*` to `https://vornex-spectra.ethiodeploy.app` and serves all other paths from Pages. No separate `VITE_API_BASE_URL` is needed for this project; the known Pages host and its project previews always use same-origin `/api` so session cookies are first-party. An optional Pages server-side variable `SPECTRA_API_ORIGIN` can override the upstream HTTPS origin.
- EthioDeploy: use repository root as the service root. `nixpacks.toml` and `Procfile` both run `sh scripts/start_backend.sh`; it applies migrations, creates the Django cache table if missing, collects static files, optionally provisions the owner if `SPECTRA_OWNER_USERNAME` and `SPECTRA_OWNER_PASSWORD` are both set, and starts Gunicorn on `0.0.0.0:$PORT`. Set the health check to `/api/health/` (no authentication required). The Python runtime is pinned to 3.12.
- Backend environment: set `DJANGO_DEBUG=false`, a unique `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS=vornex-spectra.ethiodeploy.app,localhost,127.0.0.1`, and a reachable PostgreSQL `DATABASE_URL`. The known API host automatically permits only the SPECTRA Pages origin and its project previews for CORS/CSRF; other hosts must configure their exact origins explicitly. Do not use `*` with credentialed requests.
- If `/api/health/` returns 503, check the backend deployment logs and PostgreSQL connectivity first; a platform 503 can occur before Django runs, so neither CORS headers nor login can be returned. The Pages worker returns JSON for upstream 5xx errors; the browser should no longer report a cross-origin CORS failure for the known Pages project. Redeploy both services after changing their configuration or code.

## Release gates

- [ ] Provision PostgreSQL, apply migrations, and provision the spectra_cache database cache table.
- [ ] Configure static asset serving and private media/storage handling. Do not expose storage/ as a public directory.
- [ ] Provision a compatible Playwright browser and enforce outbound network restrictions for website inspection.
- [ ] Configure exact CORS/CSRF origins and verify login, logout, session renewal, CSRF rejection, and login throttling over HTTPS.
- [ ] Verify owner isolation for every CRM, audit, strategy, attachment, and export endpoint.
- [ ] Verify private attachment and screenshot authorization; verify backups and deletion behavior.
- [ ] Run split-batch backend tests, frontend production build, and browser acceptance suite against the deployment candidate.
- [ ] Run python manage.py check --deploy in the actual production environment and review every warning.
- [ ] Complete an owner acceptance test using synthetic prospects before importing real data.
- [ ] Obtain explicit owner approval before DNS changes, public release, or deployment.

## Known limitations to disclose

- Lead discovery is currently controlled/manual (CSV intake and owner-directed source review), not unattended scraping. LinkedIn scraping is prohibited.
- Website analysis is bounded, passive browser inspection—not a penetration test, full Lighthouse run, or complete WCAG conformance audit.
- Only the two smoke-tested Gemini models are selectable. Other vendors and image generation are not connected.
- Outreach generation creates drafts; it does not send messages.
- Outcome analytics are descriptive, not causal or predictive.


## Current pre-deployment check result

The local production-style Django deployment check was exercised with temporary test-only values. Secure cookies, HTTPS redirect, PostgreSQL selection, explicit host/origin configuration, and a one-year HSTS max-age passed. Two warnings remain intentionally open: HSTS include-subdomains and preload. They require a confirmed domain/subdomain inventory and must not be enabled speculatively. The local development environment itself still runs with DEBUG enabled and is not a production deployment.


## Latest release-candidate regression (2026-12-13)

The full backend test inventory was executed in bounded batches: 129 tests passed across all current backend/core test modules. Browser acceptance passed for the authenticated assistant shell, direct URL entry, contextual help, responsive layout, audit history selection and deletion, login/logout, Prospect CRM, Company Intelligence, website audit and private screenshot access, bounded crawler, Strategy Memory/analytics, CSV import, Owner Profile, chat Markdown/attachments, and mobile layouts. The current report builder uses valid UTF-8 Persian labels. Frontend build, Django check, migration drift check, and secret-boundary check passed.

A production-style Django deployment check with temporary test-only values left only HSTS include-subdomains and preload warnings. Do not enable either until the real domain and subdomain HTTPS topology is confirmed. This is not a public deployment approval.

### Still required before public deployment

- Owner selects the hosting provider, region, public domain and frontend/API origin topology.
- Owner provisions production-only secret values and PostgreSQL; apply migrations and provision the database cache table.
- Confirm TLS termination and trusted proxy behavior before enabling HTTPS redirect and progressive HSTS.
- Provision private media/attachment/screenshot storage, backups, retention and a tested restore process.
- Provision a compatible Playwright browser and enforce outbound restrictions for website inspection.
- Review Gemini data handling/retention terms before submitting prospect or client data.
- Run a final live AI acceptance test using a non-sensitive public test website and synthetic prospect data.
- Obtain explicit owner approval before DNS changes, public release, or deployment.



## Recovery and latest local acceptance (2026-12-14)

- Frontend source recovery completed sufficiently for a reproducible release build: TypeScript + Vite production build passes (481 modules). The previous compiled bundle and damaged source are retained in the private recovery archive.
- Backend/core full test suite: 151/151 passed. Authenticated browser smoke: synthetic owner login, app shell, models endpoint, Prospect endpoint, session identity and logout all passed; temporary test account was deleted. No live AI generation call was made.
- Frontend build and Oxlint pass (zero lint errors; five non-blocking warnings remain). Django check, migration drift and secret-boundary checks pass.
- Production-style Django check with test-only values passes HTTPS redirect and one-year HSTS max-age; HSTS include-subdomains and preload remain disabled until every relevant hostname is confirmed HTTPS-only.
- This local verification is not a public deployment. Hosting provider/region, public domain and same-origin routing, production PostgreSQL credentials, private persistent media storage, backups/restore, secret-manager values, Gemini key, Playwright runtime/network controls, privacy review and final production acceptance remain owner-controlled gates.



## Hosting-platform compatibility review (2026-12-14)

- Prior VORNEX projects used Cloudflare Pages for frontend, EthioDeploy for Django backend, and Neon for PostgreSQL. Reuse for SPECTRA is a proposal, not yet an explicit project-specific deployment decision.
- EthioDeploy's current Django guide supports Django from `manage.py`, runs migrations plus Gunicorn, and requires Gunicorn in requirements. Static assets need an explicit `collectstatic` build step and WhiteNoise; its app filesystem is ephemeral across deploys, so local `MEDIA_ROOT` is not production-safe. Persistent uploads require S3-compatible object storage or the platform's object-storage add-on.
- EthioDeploy's object storage add-on is Pro-only (10 GB on Pro; 50 GB on Business). Do not activate or incur this cost without owner approval. Cloudflare R2 or another S3-compatible bucket is an alternative, also requiring owner-controlled credentials and configuration.
- A single-origin Django + React deployment is preferable for SPECTRA's session/CSRF authentication unless a verified same-site proxy architecture is configured. A separate Cloudflare Pages + EthioDeploy deployment needs an explicit API routing and cookie/CSRF design before release.
- Playwright Chromium runtime, container memory, outbound crawl restrictions, and persistent private screenshot/attachment storage must be proven on the selected plan. Do not assume the default ephemeral filesystem or smallest free instance is sufficient.
- EthioDeploy docs reviewed: Django deployment, service types, and storage/add-ons. Final platform/plan, database, storage, and domain are still owner decisions.
