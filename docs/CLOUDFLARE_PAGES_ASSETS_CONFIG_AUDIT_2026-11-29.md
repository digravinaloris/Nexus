# Cloudflare Pages, static assets, and Flask configuration audit

Audit date: 2026-11-29  
Audited baseline: `7a7e2989af62b73b79caec2693aa87d1a014176d`.

## Decision summary

The current web frontend is not a standalone static site. It is a Flask/Jinja application whose templates generate URLs, render session-dependent state, and submit CSRF-protected forms. No Pages project configuration or independent static frontend was found in the repository at this baseline.

**Recommendation:** do not split the current dashboard or public HTML into Pages as a first migration step. Keep dynamic pages and the JSON/API surface on the Flask Worker path. Consider Pages only for a separately designed static frontend or a genuinely static asset bundle after its URL and cache contract is defined. This audit does not deploy or configure Cloudflare resources.

## Repository inventory

### Templates and rendering

- `web/app_factory.py` creates the Flask app with the repository's `templates/` directory and registers the existing REST, auth, public, dashboard, verification, and GitHub webhook routes.
- The templates are server-rendered Jinja pages. The dashboard templates use `url_for()` to generate route-specific destinations and include POST forms with CSRF tokens.
- The dashboard guild page contains request-time data and inline JavaScript for presence polling and dashboard actions. The shared layout also contains inline script/style content.
- The verification page loads Cloudflare Turnstile's hosted JavaScript API.
- Language/theme selection is stored in the Flask session and rendered into the dashboard templates.
- The root `/` endpoint is an existing JSON health response and must remain JSON; it is not a static landing page.
- Public status, appeal, verification, OAuth, and dashboard pages are route-driven and may contain private or session-specific data.

A static Pages copy of these templates would not execute Jinja, Flask sessions, `url_for()`, CSRF handling, or server-side authorization. Replacing these pages with a static build would require a separately scoped frontend/API implementation and route-by-route parity work.

### Static assets

- The repository tree contains `Nexus.png` as the only standalone image/static asset identified by the extension scan at this baseline.
- No repository `static/` directory, standalone CSS/JS bundle, font bundle, Pages `_routes.json`, Pages build configuration, or Pages-specific project config was found.
- The app factory does not explicitly configure a static directory. Flask's conventional `static/` route therefore has no checked-in asset directory to serve.
- The public Flask favicon route serves the root `Nexus.png`.
- The Worker WSGI entrypoint intercepts `/favicon.ico` and reads `Nexus.png` from the Wrangler `ASSETS` binding.
- The staging script explicitly copies `templates/`, `locales/`, and `Nexus.png`; it does not copy a `static/` directory. CI creates `cloudflare-spike/public/Nexus.png` before starting the WSGI Worker.

This is adequate for the currently identified logo/favicon fixture, but it is not a general static-asset pipeline. If CSS, JavaScript, fonts, or additional images are introduced, the source allowlist, staging tests, asset manifest, and Worker asset routing must be updated together.

## Wrangler and Worker routing

- `cloudflare-spike/wrangler.flask.jsonc` declares `public/` as the asset directory, binds it as `ASSETS`, and sets `run_worker_first: true`.
- The WSGI entrypoint explicitly fetches only `Nexus.png` from `ASSETS` for `/favicon.ico`. There is no general-purpose static-asset fallback in the current Flask WSGI adapter.
- With Worker-first routing, the behavior for future asset URLs must be explicitly tested. Do not assume that adding files to `public/` alone makes every URL reachable through the WSGI app.
- The native spike config and WSGI config both retain the all-zero D1 placeholder ID. They are local CI configurations, not production configurations.
- No Pages build output, Pages functions directory, production D1 binding, production domain, or production environment matrix is defined here.

Before adding static files, decide whether each URL is served by Flask, by an explicit `ASSETS.fetch()` fallback, or by a separate Pages hostname. Avoid overlapping route ownership and ambiguous fallback behavior.

## Cache and security behavior

- `web/app_factory.py` applies baseline security headers to Flask responses, including `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and a restrictive baseline CSP.
- It explicitly applies `Cache-Control: no-store`, `Pragma: no-cache`, and `Expires: 0` to login/callback/logout, dashboard, appeal, verification, and kill-switch paths.
- The favicon response currently has no explicit long-lived immutable cache policy.
- No repository-managed Pages cache rules or general static-asset cache policy were identified.
- Any future static caching must be isolated from authenticated HTML, OAuth callbacks, API responses, appeal tokens, verification flows, and other personalized routes. Do not apply a blanket cache rule to the Worker hostname.
- If assets are served directly by the Cloudflare asset layer rather than Flask, verify which security headers are applied to those responses; Flask's `after_request` hook does not automatically prove headers on responses served outside Flask.

## Required implementation and test gates

1. Keep the existing Flask/Jinja route set as the owner of dynamic HTML and preserve `/` as JSON health.
2. Build an exhaustive template-to-route inventory, including methods, redirects, session dependencies, CSRF, and permission requirements before considering any page static.
3. Define one explicit asset URL strategy and fallback contract. Test existing and missing asset paths through the actual Worker-first WSGI runtime.
4. Extend staging to include only reviewed asset directories/files; fail CI if an expected asset is absent or an unreviewed asset is silently omitted.
5. Add smoke tests for MIME types, cache headers, security headers, missing assets, favicon, and asset fallback behavior.
6. Establish cache policy by route class: immutable/versioned static assets may be cached; personalized HTML, OAuth, dashboard, appeals, verification, and API responses must remain uncacheable unless a specific safe response is proven.
7. Test 404 and 500 behavior for both Flask-owned routes and asset-layer responses. Confirm that error pages do not expose stack traces or private data.
8. Only introduce a Pages project when there is a concrete static build artifact and a documented split of URL ownership, API origin, CORS/CSRF model, redirects, and rollback behavior.

## Scope and non-goals

This audit is documentation-only. It does not change templates, route registration, cache headers, CSP, Wrangler runtime behavior, Pages settings, Cloudflare resources, secrets, DNS, production hosting, or deployment. The existing persistent Flask host remains untouched.


## Implementation update — 2026-12-13

The first narrowly scoped static asset is now implemented without changing ownership of dynamic pages:

- The shared 40 KB stylesheet has been extracted from `templates/_layout.html` into `static/nexus.css`.
- Flask disables its implicit catch-all static endpoint and exposes only the explicit `GET /static/nexus.css` route. The existing `/favicon.ico` route remains unchanged.
- The stylesheet URL carries the configured asset version (`20261213-2`). Only the exact versioned URL receives `Cache-Control: public, max-age=31536000, immutable`; an unversioned request receives a one-hour cache policy.
- Authenticated dashboard pages, OAuth routes, appeals, verification, APIs, and the JSON `/` health endpoint are not included in this cache rule.
- The Cloudflare Flask staging allowlist now includes the reviewed `static/` directory. The Worker route capability map exposes only the dedicated stylesheet endpoint as a public static asset; unknown paths remain default-deny.
- Application tests, staged Flask smoke tests, Worker route-contract tests, and the real WSGI smoke script cover the stylesheet MIME type, cache policy, security headers, and read-only methods.

This is an asset-delivery improvement for the existing Flask host and the isolated Cloudflare WSGI spike. It does not create a Pages project, change DNS or hosting, configure Cloudflare resources, or deploy the application. The full dynamic frontend remains Flask/Jinja-owned.


### Worker asset delivery clarification

The Cloudflare WSGI path serves `/static/nexus.css` through the explicit `ASSETS.fetch()` hook, not from the Python bundle filesystem. The staging script therefore copies the reviewed stylesheet into both `src/static/` (for the staged CPython smoke test) and `public/static/` (for Wrangler's Worker-first asset binding). The Worker hook maps only `/favicon.ico` and `/static/nexus.css` to fixed asset keys; it does not expose a path-based or catch-all asset proxy. The real WSGI smoke test verifies the CSS response and immutable cache headers through this binding.


### Follow-up correction — 2026-12-13

A stylesheet audit found four `color-mix()` percentages accidentally written with an extra pair of zeroes (for example `3500%` instead of `35%`). These values are outside the valid percentage range and caused the corresponding declarations to be discarded by browsers. The affected focus, toggle, stop-button, and danger-panel colors now use valid percentages. The immutable asset version is bumped to `20261213-2` so browsers and the Worker asset layer cannot retain the previous CSS indefinitely. A regression test prevents those malformed percentages from returning.


### CSS range audit follow-up — 2026-12-13

A second pass found one additional invalid `color-mix()` value (`400%`) in the stop-button border. It is now corrected to `40%`. The regression test now parses every `color-mix()` percentage and enforces the valid 0–100 range. The immutable asset version is bumped to `20261213-3` to invalidate both prior CSS variants.
