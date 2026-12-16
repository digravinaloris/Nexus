# Cloudflare runtime configuration matrix (2026-12-16)

Baseline: `main` at `782ef67a117ba14a3f37a57d805833dced5ea11c`.

This matrix records configuration names read by the current Flask app, isolated Worker spike, and persistent bot-host endpoint. It describes source expectations only. It does not show that any staging or production values, bindings, databases, or secrets exist.

## Cloudflare Flask Worker

| Name | Type | Source use | Environment / status |
|---|---|---|---|
| `DB` | D1 binding | `D1SessionInterface` stores encrypted sessions and one-time OAuth state | The spike config declares this binding with an all-zero placeholder database ID. No production database is configured. |
| `ASSETS` | Static asset binding | The WSGI wrapper fetches the favicon image from the asset binding | Spike-only `public/` directory and routing; not a general static-file fallback. |
| `FLASK_SECRET_KEY` | Secret | Flask application secret; app factory fails startup if absent | Required by app construction. Provision separately per environment. |
| `DISCORD_CLIENT_ID` | Non-secret setting | OAuth authorization and token exchange | Use the client ID matching that environment's exact redirect URI. |
| `DISCORD_CLIENT_SECRET` | Secret | Discord OAuth token exchange | Separate test/staging and production credentials. |
| `DISCORD_REDIRECT_URI` | Non-secret setting | OAuth callback URI and public-base fallback | Must exactly match the Discord application registration for that environment. No URI change is authorized by this inventory. |
| `PUBLIC_BASE_URL` | Non-secret setting | Public URL generation and Turnstile configuration | Must match the HTTPS origin used by the Worker; required for a configured Turnstile flow. |
| `TOTP_SECRET` | Secret | Public owner security workflow | Keep private and environment-specific. |
| `TURNSTILE_SITE_KEY` | Public site setting | Browser widget configuration | A site key may be rendered in HTML; use the environment's matching public hostname. |
| `TURNSTILE_SECRET_KEY` | Secret | Server-side Turnstile verification | Pair only with that environment's site key. |
| `GITHUB_RELEASE_WEBHOOK_SECRET` | Secret | GitHub webhook signature validation | Required before enabling the webhook integration. |
| `NEXUS_REQUIRE_SERVER_SIDE_SESSIONS` | Boolean setting | Opt-in session-interface gate in the generic app factory | The dedicated `create_cloudflare_web_app()` path enforces the gate directly. Production must never fall back to Flask's signed-cookie session. |
| `NEXUS_SESSION_ACTIVE_KEY_VERSION` | Integer setting | Selects the encryption key for new D1 session records; spike default is `2` | Choose through a documented key-rotation procedure; production policy is not approved. |
| `NEXUS_SESSION_ENCRYPTION_KEY_V1`, `NEXUS_SESSION_ENCRYPTION_KEY_V2` | 32-byte AES key secrets, encoded as 64 hex characters | Decrypt retained session records and encrypt records using the active version | Names follow the spike's versioned key getter. Values must be environment-specific; no values are provisioned. |
| `NEXUS_BOT_SERVICE_URL` | Non-secret HTTPS origin | Worker Fetch calls the persistent bot's internal dispatch endpoint | Must be HTTPS outside local spike mode; production endpoint and network policy are not configured. |
| `NEXUS_BOT_SERVICE_KEY_ID` | Non-secret key identifier | Selects the HMAC key on the bot endpoint | Must correspond to the Worker secret and bot-host keyring. |
| `NEXUS_BOT_SERVICE_HMAC_SECRET` | Secret, at least 32 bytes encoded as hex | Signs Worker-to-bot requests | Use a separate key per environment and a documented overlap/rotation procedure. |
| `NEXUS_PUBLIC_STATUS_ENABLED` | Boolean setting | Enables a spike-only public status route | Test fixture flag; not a production route-enablement contract. |
| `SPIKE_LOCAL_TEST_MODE`, `SPIKE_ALLOW_LOCAL_BOT_SERVICE_HTTP` | Test-only flags | Select fixture OAuth responses or permit local HTTP transport | Never set in staging or production. |
| `API_KEY` | Legacy/test setting | Included in the spike's copied runtime-settings list | No current mobile REST route is registered; do not provision it for this migration without a separate product requirement. |

The spike reads the secrets and variables from per-request Worker bindings in `cloudflare-spike/src/flask_app_worker.py`. The two `wrangler*.jsonc` files are local spike configuration, not production manifests.

## Persistent bot host

| Name | Type | Source use | Environment / status |
|---|---|---|---|
| `TOKEN` | Secret | Discord Gateway bot token | Remains on the persistent bot host; never add to Worker bindings. |
| `MONGO_URI` | Secret | MongoDB connection for bot and existing web adapter | Remains on the persistent host; the Worker must not connect through PyMongo. |
| `FLASK_SECRET_KEY` | Secret | Existing Flask/Render application | Current production startup still uses the default signed-cookie session; changing to an opaque backend requires a separate implemented and verified integration. |
| `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `DISCORD_REDIRECT_URI`, `PUBLIC_BASE_URL` | OAuth settings/secrets | Existing web OAuth flow | Keep current Render values unchanged until an approved migration and rollback plan are ready. |
| `NEXUS_BOT_SERVICE_INTERNAL_ENABLED` | Boolean setting | Registers the internal dispatch endpoint only when set to `true` | Defaults disabled; keep disabled until bot-host endpoint rollout is explicitly approved. |
| `NEXUS_BOT_SERVICE_HMAC_KEYS` | Secret keyring | Verifies signed Worker-to-bot requests | Must match a provisioned Worker key ID/secret; no production keyring exists in this source-only inventory. |
| `SENTRY_DSN` | Secret/endpoint | Optional error reporting in the bot process | Bot-host configuration only; not a Worker binding in the current spike. |

This table lists variables confirmed in current source references, not every setting used by Render, Discord, MongoDB, or external providers. Host-specific settings such as process port and deployment commands remain outside the Worker configuration.

## Promotion and separation requirements

- Keep local, staging, and production D1 databases, OAuth applications, Turnstile site keys, webhook secrets, session-encryption keys, and BotService HMAC keys separate.
- Keep production-only credentials out of Wrangler files, Git, preview builds, Pages-exposed variables, logs, and browser cookies.
- The current Wrangler D1 IDs are placeholders. Do not copy them into a deployment or treat them as provisioned resources.
- Set secret values through the target platform's secret store only after a separate staging/provisioning approval; this document does not request or perform that action.
- Do not enable authenticated routes until server-side sessions, route-operation coverage, bot-side authorization, CSRF, cache behavior, and the staged OAuth flow pass the production-readiness gates.
- Keep the existing Render host and configuration as the rollback path until a separately approved cutover.

## Evidence and limits

- `web/app_factory.py`: generic Flask settings and server-side-session requirement.
- `main.py` and `web/internal_bot_service.py`: bot-host settings and opt-in signed endpoint.
- `cloudflare-spike/src/flask_app_worker.py`: Worker setting names, D1 session-key lookup, OAuth transport, and signed BotService construction.
- `cloudflare-spike/wrangler.flask.jsonc`: spike D1 and asset binding declarations, including the placeholder database ID.
- `docs/CLOUDFLARE_SESSION_PRODUCTION_READINESS_2026-12-03.md`: OAuth session deployment gates.

Source inspection does not prove that the Workers runtime supports every dependency, that any live environment contains these settings, or that a staging OAuth round trip succeeds. Those require isolated staging resources and runtime verification.
