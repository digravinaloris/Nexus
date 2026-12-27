# Nexus standalone website preview

A responsive, frontend-only Nexus website and interactive dashboard demonstration.

## Run locally

Open `index.html` in any modern browser. It works without Python, Flask, a Discord bot process, Discord OAuth, an API, a database, or Cloudflare bindings.

## Included

- Public Nexus landing page with product overview and feature sections.
- Interactive dashboard demo: overview, moderation, tickets, AutoMod, verification, and settings.
- Local demo actions: create sample moderation cases and tickets, filter records, and change ticket states.
- Preferences saved in the browser with `localStorage`: theme, language, and protection toggles.
- OLED-black dark appearance, blue brand accent, and a carefully tuned light appearance.
- Responsive desktop and mobile layouts, keyboard focus states, reduced-motion support, and reduced-transparency fallback.
- French and English interface copy.

## Data and safety

This is a standalone product preview, not a live control panel. All names, activity, metrics, and records are fictional. Changes stay in the current browser profile and never reach Discord, Nexus bot services, Flask routes, MongoDB, OAuth, or Cloudflare. Reset the demo from **Settings → Local data**.

The existing Flask application, production routes, and bot integration are not modified by this preview.
