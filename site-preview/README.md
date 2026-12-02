# Nexus static site preview

This directory contains a standalone, frontend-only dashboard mockup.

## Preview locally

Open `index.html` directly in a modern browser. No Python environment, Flask server, Discord connection, API, database, OAuth credentials, or Cloudflare bindings are required.

## Scope

- Responsive dashboard shell with mobile navigation.
- Overview, moderation, tickets, AutoMod, verification, settings, and integrations screens.
- OLED-black dark theme with a contrasting violet accent, plus a clean light theme.
- French / English language selector.
- Local-only interactions: navigation, theme and language switches, demonstration notices, and switches.
- All displayed server names, counts, users, and activity are fictional.

## Important

This is a design preview, not a production dashboard. It does not call Nexus routes or APIs, does not submit forms, and does not persist settings. The existing Flask routes and templates are untouched by this preview branch.