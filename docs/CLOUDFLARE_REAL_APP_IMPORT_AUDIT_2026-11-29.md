# Cloudflare real Flask application import and runtime compatibility audit

**Baseline:** `main` at `a4d6d55483f0616d87dfde12db9e864ddeac5a74` (2026-11-29)  
**Scope:** import-time dependency graph and obvious runtime assumptions for `web.app_factory.create_cloudflare_web_app()`.  
**Status:** static source audit only. This is not a successful Worker compatibility test and does not authorize deployment.

## Executive summary

The real Flask application factory is substantially more isolated from the Discord bot than `main.py`: importing `web.app_factory` does not import `main.py`, and the inspected route modules do not directly import `discord.py`, `pymongo`, or `motor` at module scope. Bot access is routed through `web.bot_service.get_bot_service()`, whose in-process adapter is imported lazily when selected.

That is a useful architectural seam, but it does **not** make the complete Flask app Worker-ready. The main gaps found in this pass are:

1. Runtime dependency declaration is incomplete for the real app: `cloudflare-spike/pyproject.toml` declares only Flask in `project.dependencies`, while `PyYAML` and `pyotp` are in the development dependency group. Yet `localization/i18n.py` imports `yaml` at module import and `web.public` imports `pyotp` at module import.
2. Flask's real app factory uses filesystem-backed template loading from the repository's `templates/` directory. The current spike instead uses `render_template_string`; it does not demonstrate that the real template tree is packaged or resolvable in the Worker runtime.
3. `localization/i18n.py` reads YAML files from the repository's `locales/` directory. The translation files therefore need an explicit, tested packaging/loading strategy.
4. `web.public` serves `Nexus.png` using `send_from_directory` and a path derived from `__file__`; this is another filesystem asset assumption.
5. The PDF export helper imports ReportLab inside the PDF-building function. This does not block initial import, but the PDF route is not proven compatible with the Worker runtime and must be explicitly tested, adapted, or disabled there.

**Recommendation:** do not wire `create_cloudflare_web_app()` into the Worker entry point yet. First make runtime dependencies and app assets explicit, then prove the full app can be constructed and serve representative routes under the actual Workers Python runtime.

## Import-time dependency map

| Module | Module-scope imports / behavior observed | Initial assessment |
| --- | --- | --- |
| `web.app_factory` | Flask, `localization.i18n`, auth, dashboard, webhook, public, verify, CSRF, REST blueprint | Imports the complete route graph immediately; no direct Discord or Mongo import observed. |
| `web.auth` | Standard library, Flask, OAuth helpers, BotService accessor; `requests` transport is lazy via `importlib` | Import itself avoids loading Requests; OAuth request execution still needs a Worker-compatible HTTP transport. |
| `web.dashboard` | Flask, catalogs, calendar helpers, localization, utility helpers, dashboard helpers, auth, BotService; audit export helper | No direct Discord/Mongo import observed. PDF implementation defers ReportLab imports until called. |
| `web.rest_api` | Flask/Werkzeug, BotService accessor, feature catalog | No direct Discord/Mongo import observed. |
| `web.github_webhook` | Standard library, Flask, BotService accessor, routing | No external runtime dependency observed at module scope. |
| `web.public` | Flask, `pyotp`, helpers, BotService accessor, routing | `pyotp` is a mandatory import for app construction; serves a repository image by filesystem path. |
| `web.verify` | Flask, Turnstile helpers, BotService accessor, routing | Turnstile imports Requests only when no injected HTTP client is supplied; Worker must inject/use a supported fetch transport. |
| `web.csrf` | Standard library and Flask | No external dependency observed. |
| `localization.i18n` | Flask, `yaml`; defines a path to `locales/` and opens translation files | PyYAML is required at import; locale files must be available at runtime. |
| `web.bot_service` | Flask context helpers; in-process adapter imported inside the adapter-selection path | Preserves a useful separation from the bot process. Verify production Worker always injects the signed remote adapter and cannot fall back to in-process mode. |
| `web.internal_bot_service` | Flask and local transport/signing modules; `pymongo.errors.DuplicateKeyError` imported inside a runtime path | Not imported by the normal app factory unless internal service options are supplied. Keep it out of the Worker app unless explicitly needed. |

## Runtime and packaging gaps

### Dependencies

Current `cloudflare-spike/pyproject.toml`:

- `project.dependencies`: Flask only.
- `dependency-groups.dev`: PyYAML, pyotp, workers-py, workers-runtime-sdk.

The actual app import graph requires at least Flask, PyYAML, and pyotp before route registration completes. Merely having a package in a development group is not proof it is installed in a deployed Worker bundle. The spike should declare actual app runtime dependencies separately from tooling/test dependencies, after confirming package support in the Workers Python runtime.

Additional conditional dependencies:
- Requests is imported lazily by the default OAuth and Turnstile HTTP paths. A Worker integration should inject a fetch-backed client and test that the Requests fallback is never reached.
- ReportLab is imported only when the PDF export function executes. Do not treat it as an app-startup blocker, but do not claim PDF support until the Worker runtime test passes.
- No direct module-scope `discord.py`, `pymongo`, or `motor` import was found in the route graph inspected here.

### Templates and static assets

The real factory sets its template folder to the repository's `templates/` directory by default. Routes call `render_template()`. The Worker spike's current use of `render_template_string()` bypasses this packaging requirement and therefore does not validate real dashboard/public templates.

`localization.i18n` resolves locale YAML files relative to the repository and opens them from disk. `web.public` also resolves `Nexus.png` from the repository root and serves it with `send_from_directory`.

Before integration, choose and test one explicit strategy:
- bundle templates, locale data, and static assets as Worker-accessible package data/resources; or
- move rendering/assets behind a supported asset binding/static host with a deliberate route strategy.

Do not silently rely on a local checkout filesystem layout.

### Runtime services

`create_cloudflare_web_app()` enforces a server-side session interface with opaque cookies, encrypted payloads, and OAuth state consume/rotation/revocation hooks. The current `D1SessionInterface` is in the spike and remains a prototype; its local test key getter is not production key provisioning.

The production Worker integration must inject:
- a production-configured D1 session adapter satisfying the factory contract;
- a signed remote BotService client;
- a Worker-compatible outbound HTTP client for Discord OAuth and Turnstile;
- explicit template/locale/static asset resources.

The Worker must not import or initialize `main.py`, Discord Gateway, or MongoDB. Do not permit a silent fallback to the in-process BotService or Flask's default client-side session interface.

## Ordered integration plan

1. **Dependency proof:** split actual runtime dependencies from dev/test dependencies; confirm each runtime package is supported by Workers Python and add an import smoke test for the full app factory.
2. **Asset proof:** package the real templates, locale YAML, and `Nexus.png`; test representative template rendering and locale loading in the Worker runtime.
3. **Transport injection:** add explicit fetch-backed HTTP client injection for OAuth and Turnstile; test that Requests is never imported on Worker paths.
4. **Bot boundary:** inject only the signed remote BotService client; add a startup assertion/test that Worker configuration cannot select the in-process adapter.
5. **Session boundary:** replace the local test-only D1 key getter with production secret-backed configuration; exercise atomic OAuth consume, session rotation, revocation, expiry, and key rotation in integration tests.
6. **Route coverage:** test login/callback/logout, dashboard authorization, CSRF, public appeal/verification reads and writes, webhook verification, error pages, and asset delivery under the actual Worker runtime.
7. **Feature-specific compatibility:** decide whether PDF audit export is supported, moved to a separate service, or disabled on Worker; test the chosen behavior.
8. **Separate release gate:** only after all of the above pass, prepare a reviewed production cutover plan. No DNS, secrets, Cloudflare resources, or deployment changes are part of this audit.

## Evidence and limitations

Reviewed on the baseline commit:
- `web/app_factory.py`
- `web/auth.py`
- `web/dashboard.py`
- `web/rest_api.py`
- `web/github_webhook.py`
- `web/public.py`
- `web/verify.py`
- `web/csrf.py`
- `web/bot_service.py`
- `web/internal_bot_service.py`
- `web/dashboard_utils.py`
- `localization/i18n.py`
- `security/turnstile.py`
- `audit_helpers/export_utils.py`
- `cloudflare-spike/pyproject.toml`
- `cloudflare-spike/src/worker.py`
- `cloudflare-spike/src/d1_session_interface.py`
- `main.py`

This is a static source review. It does not prove the full application can import, render templates, access assets, or execute every route under Workers Python. Runtime compatibility must be established by tests in that runtime, not inferred from local Flask tests.
