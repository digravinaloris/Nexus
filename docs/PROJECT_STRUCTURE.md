# Project structure

Nexus keeps its Discord bot entrypoint at the repository root while implementation modules live in focused packages.

## Main packages

| Path | Responsibility |
|---|---|
| `main.py` | Discord bot entrypoint and startup orchestration |
| `nexus_runtime/` | Shared process state, bot reference, and MongoDB collection registry |
| `cogs/` | Discord commands and event handlers |
| `services/` | Bot-backed operations, including server backup snapshots and safe restoration, shared by Discord commands and the in-process web adapter |
| `security/` | Turnstile integration and member verification flows |
| `stores/` | MongoDB persistence and data-access functions |
| `web/` | Flask app factory, routes, dashboard, API, and bot-service adapters |
| `catalogs/` | Shared command metadata and feature-toggle definitions |
| `audit_services/` | Audit journal queries and database-backed exports |
| `audit_helpers/` | Audit visualization and export formatting helpers |
| `helpers/` | Dependency-light shared utilities |
| `localization/` | Translation loading and language/theme helpers |
| `nexus_logging/` | Structured JSON logging |
| `nexus_utils/` | Standalone authenticated transcript archive service; independent of the bot process and main Flask app |
| `fallback/` | Minimal emergency bot/web runtime; intentionally isolated from the full Nexus application |
| `locales/` | English and French YAML translations |
| `templates/` | Flask/Jinja templates |
| `assets/` | Static images and other application assets |
| `tests/` | Automated tests and architecture guards |

## Legacy compatibility modules

The `compat/` package contains small re-export modules for integrations that still use the former module interfaces. Production code must import canonical modules directly from their owning packages; `compat/` is reserved for migration and legacy callers.

**New code should import from the owning package**, for example:

```python
from nexus_runtime import core
from services.discord_logging import log_dashboard_action
from stores.config_store import get_config
from security.verification import create_challenge
from helpers.utils import parse_duration
```

Do not add new implementation logic to compatibility aliases. Keep `main.py` as the root entrypoint unless the deployment/startup contract is deliberately changed and covered by tests.

## Runtime boundaries

- **Full Nexus runtime:** `main.py` starts the Discord bot and the primary Flask application. The `web/` package owns Flask construction and route registration; bot-dependent web operations must use the `BotService` boundary rather than importing `main.py` from web modules.
- **Nexus Utils:** `nexus_utils/` is a separate service with its own MongoDB configuration and API key. It must not import `main.py`, reuse the bot's MongoDB client, or become a required dependency for ticket closure. Its `/healthz` endpoint is process liveness; `/readyz` checks transcript-storage readiness.
- **Emergency fallback:** `fallback/main.py` is an independent recovery entrypoint. It uses only environment configuration and the existing Python dependencies; it must not import the full Nexus runtime, web dashboard, stores, or MongoDB. It intentionally provides only essential moderation and join/leave behavior.

Keep these processes independently startable. A failure or missing configuration in Nexus Utils or the fallback runtime must not prevent the primary Nexus process from starting.
