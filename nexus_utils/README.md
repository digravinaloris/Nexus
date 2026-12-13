# Nexus Utils — transcript API

Nexus Utils is an independently hosted Flask service. It does not import the Discord bot or the main Nexus web application.

## Run

Configure these environment variables:

- `NEXUS_UTILS_API_KEY`: a random secret with at least 32 characters. Keep it private and share it only with trusted Nexus services.
- `NEXUS_UTILS_MONGODB_URI`: MongoDB connection URI for the Utils database.
- `NEXUS_UTILS_DB_NAME`: optional database name (defaults to `nexus_utils`).

The repository-level `render.yaml` contains an optional free Render web-service blueprint for this standalone app. It has automatic deploys disabled, uses a bounded Waitress server, and checks `/healthz`. To provision it, connect the repository to Render and review/apply the blueprint yourself. Supply the MongoDB URI when prompted. Copy the generated `NEXUS_UTILS_API_KEY` into the Nexus bot service as `NEXUS_UTILS_API_KEY`; set `NEXUS_UTILS_URL` there to the Utils service HTTPS origin.

Expose the WSGI application as `nexus_utils.wsgi:app` using a production WSGI server. The service provides `GET /` and `GET /healthz` liveness endpoints, plus `GET /readyz` to verify transcript storage availability. Use `/healthz` for process liveness and `/readyz` for deployment readiness. Readiness requires both reachable transcript storage and a valid API key. Transcript endpoints are authenticated:

- `POST /api/v1/transcripts` stores a transcript and returns an opaque `transcript_id`.
- `GET /api/v1/transcripts/<transcript_id>` retrieves the stored transcript.

Send `Authorization: Bearer <NEXUS_UTILS_API_KEY>` on both API requests. The API key must be at least 32 characters. Transcript uploads require JSON containing string `guild_id`, `channel_id`, `ticket_name`, and `html` fields. Discord IDs must be numeric, the HTML must be a complete HTML document, and its UTF-8 size is limited to 1 MB.

The service never exposes transcript contents through a public URL: both storage and retrieval require authentication. The opaque ID is an identifier, not an authorization credential. The Nexus bot can optionally upload closed-ticket transcripts to this API when `NEXUS_UTILS_URL` and `NEXUS_UTILS_API_KEY` are configured. If the archive is unavailable, the bot preserves its existing Discord transcript delivery. No production service, DNS record, or deployment is changed by this code.
