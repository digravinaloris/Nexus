# Nexus Utils ticket transcript integration

The bot can optionally archive each closed ticket transcript in the standalone
Nexus Utils service while continuing to send the existing HTML attachment to
the configured Discord log channel and ticket opener.

Configure these variables on the **Nexus bot** service:

- \`NEXUS_UTILS_URL\`: HTTPS origin of the independently hosted Utils service
  (for example, \`https://utils.example\`; do not include an API path).
- \`NEXUS_UTILS_API_KEY\`: the same random secret configured as
  \`NEXUS_UTILS_API_KEY\` on Nexus Utils; use at least 32 characters.

Both values are optional. If either is absent, Nexus keeps the existing
Discord-only transcript flow. If the service is unreachable, rejects the
upload, or returns an invalid response, ticket closure and Discord transcript
delivery continue. The failure is logged without including the API key or
transcript contents.

Uploads use HTTPS, a short connect/read timeout, a bounded HTML payload, and
\`allow_redirects=False\`. A successful upload returns an opaque archive ID,
which is included in the staff log message. The ID is not a public URL and is
not an authorization credential; retrieval remains authenticated through the
Nexus Utils API.

No hosting, DNS, secret provisioning, or deployment is performed by this PR.
