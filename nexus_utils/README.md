# Nexus Utils — transcript API

Nexus Utils is an independently hosted Flask service. It does not import the Discord bot or the main Nexus web application.

## Run

Configure these environment variables:

- `NEXUS_UTILS_API_KEY`: a random secret with at least 32 characters. Keep it private and share it only with trusted Nexus services.
- `NEXUS_UTILS_MONGODB_URI`: MongoDB connection URI for the Utils database.
- `NEXUS_UTILS_DB_NAME`: optional database name (defaults to `nexus_utils`).

Expose the WSGI application as `nexus_utils.wsgi:app` using a production WSGI server. The service provides `GET /` and `GET /healthz` liveness endpoints, plus `GET /readyz` to verify transcript storage availability. Use `/healthz` for process liveness and `/readyz` for deployment readiness. Transcript endpoints are authenticated:

- `POST /api/v1/transcripts` stores a transcript and returns an opaque `transcript_id`.
- `GET /api/v1/transcripts/<transcript_id>` retrieves the stored transcript.

Send `Authorization: Bearer <NEXUS_UTILS_API_KEY>` on both API requests. The API key must be at least 32 characters. Transcript uploads require JSON containing string `guild_id`, `channel_id`, `ticket_name`, and `html` fields. Discord IDs must be numeric, the HTML must be a complete HTML document, and its UTF-8 size is limited to 1 MB.

The service never exposes transcript contents through a public URL: both storage and retrieval require authentication. The opaque ID is an identifier, not an authorization credential. This first increment provides the standalone service and persistence API; wiring the bot's ticket-close flow to it is a separate integration step. No production service, DNS record, or deployment is changed by this code.
