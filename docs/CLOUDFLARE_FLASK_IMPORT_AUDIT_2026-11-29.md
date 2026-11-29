# Cloudflare migration: production Flask import and runtime audit

Audit date: 2026-11-29  
Audited baseline: `main` at `a4d6d55483f0616d87dfde12db9e864ddeac5a74`

## Executive summary

The production Flask application factory is separated from `main.py`, and the route modules do not directly import the Discord Gateway client or MongoDB collections at module scope. That is useful groundwork, but it does **not** make the application Worker-ready.

The import graph still has concrete Worker packaging and filesystem requirements:

- `localization.i18n` imports PyYAML immediately and reads both locale YAML files from the repository filesystem while the module is imported.
- `web.public` imports `pyotp` immediately.
- `web.dashboard` imports all dashboard helpers and both export helper functions immediately. The PDF helper itself imports ReportLab only when PDF generation is requested, so ReportLab is not an import-time blocker, but that route still needs an explicit runtime decision.
- `create_web_app()` resolves the repository root from `__file__` and defaults the Jinja template directory to `<repo>/templates`. Public routes also serve `Nexus.png` from the repository root. The Worker package must explicitly include and successfully load those files.
- The Cloudflare spike's `pyproject.toml` declares only Flask as a project/runtime dependency. PyYAML, pyotp, and the Workers SDK are in its dev dependency group. That manifest is not yet a production dependency manifest for importing the real Flask application.

**Decision:** do not wire `create_cloudflare_web_app()` into the current Worker entry point yet. First create a production Worker package/import smoke test with an explicit runtime dependency set and packaged templates/locales/assets. Do not copy the full root `requirements.txt` into the Worker: it includes Discord, PyMongo, Waitress, and heavyweight packages that belong outside the Worker.

## Import-time dependency matrix

| Module reached by `web.app_factory` | Import-time dependencies observed | Worker assessment |
|---|---|---|
| `localization.i18n` | Flask, PyYAML; reads `locales/en_us.yml` and `locales/fr_fr.yml` at import | **Blocker until packaged.** Add a tested PyYAML runtime dependency or replace YAML loading with a Worker-safe generated/static catalogue. Package locale files or remove filesystem reads. |
| `web.auth` | Flask, stdlib, `web.oauth_utils`, `web.bot_service`, `web.routing` | No direct Discord SDK import. `requests` is loaded lazily by the fallback OAuth transport; Worker must inject a Fetch-compatible OAuth transport and test OAuth endpoints. |
| `web.dashboard` | Flask, `audit_helpers.visuals`, `audit_helpers.export_utils`, catalogs, calendar helpers, i18n, helpers, dashboard utils, auth, bot-service boundary | No direct Discord/Mongo import in the observed top-level imports. CSV is stdlib. ReportLab is imported inside the PDF builder only; PDF export should remain disabled or be delegated until a Worker-compatible implementation is proven. |
| `web.github_webhook` | Flask, stdlib, bot-service boundary, route names | Import graph is light; webhook dispatch still needs a fully implemented remote service contract and idempotency tests. |
| `web.public` | Flask, **pyotp**, helpers, bot-service boundary, route names | **Blocker until packaged.** Add/test pyotp as a runtime dependency or move TOTP verification behind a narrow remote service operation. Do not bundle the bot/database adapter. |
| `web.verify` | Flask, `security.turnstile`, bot-service boundary, route names | Turnstile HTTP client is injectable; verify the default transport does not load CPython-only libraries on the Worker path. Current production route still requests the raw challenge DTO. |
| `web.csrf` | Flask, stdlib | Light import graph; behavior still depends on the injected server-side session interface and route parity tests. |
| `web.rest_api` | Flask/Werkzeug, bot-service boundary, feature catalog | No direct Discord/Mongo import at module scope; route coverage and remote method parity remain incomplete. |
| `web.bot_service` | Flask app context helpers, stdlib typing | The in-process adapter is imported lazily by the fallback path. Worker startup must inject the remote adapter explicitly and fail closed rather than falling back to in-process bot/database imports. |
| `web.internal_bot_service` | Imported only when optional internal service registration is requested | Keep out of the Worker app. It is the bot-host internal endpoint, not a Worker dependency. |

## Runtime and filesystem findings

### Dependencies

The root `requirements.txt` is for the combined bot/web process and includes `discord.py`, `pymongo`, `dnspython`, `waitress`, Pillow, Matplotlib, ReportLab, translation and monitoring packages, plus test tools. It must not be used as the Worker lockfile.

The isolated `cloudflare-spike/pyproject.toml` currently lists Flask under project dependencies. PyYAML, pyotp, and Workers runtime packages are listed in the dev dependency group. This is sufficient for the isolated spike's current entry point, but **not** for the production Flask import graph. The real app's minimum direct import-time additions currently evidenced are PyYAML and pyotp.

Do not infer Pyodide/Workers compatibility merely because a package installs under local CPython. Pin the Worker runtime versions and run the actual import/startup smoke test inside the supported Cloudflare Python runtime.

### Templates, locale files and static files

`web.app_factory.create_web_app()` derives a repository root using `Path(__file__).resolve().parent.parent` and points Flask's template loader at the repository `templates/` directory by default. The locale module independently reads `locales/en_us.yml` and `locales/fr_fr.yml` from disk during import. The public favicon/logo route serves `Nexus.png` from the repository root.

The Worker build therefore needs an explicit asset strategy and tests for:
- all templates referenced by registered routes, including inherited templates/includes;
- both locale files;
- `Nexus.png`;
- Flask/Jinja template loader behavior under the Worker package layout;
- path resolution without assuming a conventional writable/current working directory.

Pages static assets and Worker-served Jinja templates must have a deliberate split. Do not silently drop templates or fall back to empty locale data.

### Service injection and route safety

`create_cloudflare_web_app()` enforces server-side opaque-cookie session capabilities, but the factory still registers the complete production route set. A future Worker bootstrap must inject both:
1. the production D1-backed session interface with production secrets and atomic OAuth-state consumption; and
2. a Worker-native signed remote BotService client.

The BotService fallback lazily imports `InProcessBotService` when no adapter is injected. The Worker bootstrap must always inject the remote adapter and include a test proving a missing adapter fails closed without importing bot runtime modules.

The existing Worker spike's verification snapshot endpoint does not by itself migrate the production `/verify/<token>` page. The current Flask `web.verify` route still calls `verify_get_valid_challenge()` and subsequently needs the member ID for the role grant. The full POST workflow must be represented by narrowly scoped remote operations with bot-side validation and authorization; the Worker must not receive raw challenge storage fields.

Likewise, public appeal GET now uses the safe form snapshot, but appeal POST/review and the kill-switch flow still require separate remote-service security and parity work.

## Worker source-packaging constraint (verified against Cloudflare documentation)

The current spike entry point is `cloudflare-spike/src/worker.py`, while the production Flask modules live in repository-root directories such as `web/`, `localization/`, `security/`, `helpers/`, and `audit_helpers/`. The current Worker configuration does not define a custom build step or a source-staging process that copies those modules into the Worker package.

Cloudflare's Python Worker packaging model vendors runtime dependencies under `python_modules/`; Wrangler's Python Worker configuration describes that directory as the dependency bundle. The Worker entry point and application source therefore need an explicit, reproducible packaging step. Merely adding the repository root to `sys.path` in local CPython would not prove those source files are uploaded to the Worker.

The supported Flask integration itself is straightforward: Cloudflare documents Flask through `workers.wsgi` and `wsgi.entrypoint(app)`. That confirms Flask is a viable framework, but it does not automatically package Nexus's existing source tree, Jinja templates, YAML locales, or static files.

### Required packaging design before the real-app smoke test

1. Add a deterministic build/staging script that copies only the reviewed production import closure into a dedicated Worker source package. Do not copy the repository wholesale.
2. Preserve package boundaries and absolute imports used by the current application, or introduce a deliberate namespace/package refactor with parity tests. Do not rely on an untracked local `PYTHONPATH`.
3. Stage the Jinja templates, `locales/en_us.yml`, `locales/fr_fr.yml`, and `Nexus.png` explicitly. Verify their paths inside the Worker runtime rather than assuming repository-relative paths survive packaging.
4. Keep `workers-py` and `workers-runtime-sdk` as development tooling. Runtime packages imported by the production app must be declared in `[project].dependencies` and resolved by `pywrangler`; the current spike puts PyYAML and pyotp only in the dev group.
5. Add a CI check that builds the staged package from a clean checkout, rejects unexpected modules (especially Discord, PyMongo, Waitress, and bot-host internals), then starts the Worker and imports the actual `create_cloudflare_web_app()` factory with test-only session and remote BotService adapters.
6. Render representative real templates and exercise locale lookup in that same Worker smoke test. A CPython-only import test is insufficient.

Cloudflare's current documentation confirms that Python Workers use Pyodide and that Pywrangler resolves and bundles the project's runtime dependencies. It also documents Flask's WSGI entrypoint. See:
- https://developers.cloudflare.com/workers/wrangler/configuration/#python-workers
- https://developers.cloudflare.com/workers/framework-guides/apis/flask/
- https://developers.cloudflare.com/workers/languages/python/packages/

**Decision:** the next implementation PR should establish the deterministic source-staging/build pipeline and its Worker-runtime smoke test. Do not add PyYAML/pyotp to the existing spike's runtime dependency list until the real app's staged import closure is actually exercised; doing so alone would create the appearance of readiness without making the production source importable.

## Recommended next steps

1. Add a dedicated Worker dependency lock/manifest for the **real Flask app**, not the isolated spike. Include only dependencies proven necessary by the import graph.
2. Add a Worker-runtime import smoke test that imports `web.app_factory` and calls `create_cloudflare_web_app()` with test-only session and BotService adapters. The test must run inside the actual Workers Python runtime.
3. Package templates, locale data, and `Nexus.png`; test representative template rendering and locale lookup in the Worker runtime.
4. Inject a Worker-native OAuth HTTP transport and signed remote BotService client. Add a regression test that fails if the in-process adapter or Discord/PyMongo modules enter the Worker import graph.
5. Decide the PDF export path (remote bot service, pre-generated artifact, or a separately proven Worker-compatible renderer). Do not add ReportLab to the Worker bundle by default.
6. Implement and test the complete remote verification and public security workflows before exposing those production routes from the Worker.
7. Only after import/startup, route parity, session, security and operational gates pass should a separate production cutover be proposed.

## Explicit non-goals

This audit changes no runtime behavior. It does not create Cloudflare resources, deploy a Worker or Pages site, upload secrets, change DNS/OAuth redirect URIs, migrate data, or alter the existing Render/Flask startup path.

## Files reviewed

- `web/app_factory.py`, `main.py`
- `web/auth.py`, `web/dashboard.py`, `web/dashboard_utils.py`, `web/rest_api.py`, `web/github_webhook.py`, `web/public.py`, `web/verify.py`, `web/csrf.py`
- `web/bot_service.py`, `web/internal_bot_service.py`, `web/template_transport.py`, `web/bot_service_signing.py`
- `localization/i18n.py`, `security/turnstile.py`, `audit_helpers/export_utils.py`, `audit_helpers/visuals.py`, `helpers/utils.py`
- `requirements.txt`, `cloudflare-spike/pyproject.toml`, `cloudflare-spike/src/worker.py`, `cloudflare-spike/src/d1_session_interface.py`
- `docs/CLOUDFLARE_COMPATIBILITY_INVENTORY.md`, `docs/CLOUDFLARE_CURRENT_STATE_AUDIT.md`, `docs/CLOUDFLARE_PRODUCTION_SESSION_DESIGN.md`
