"""Read-only preflight for a separately configured Cloudflare staging Worker.

This checks local Wrangler configuration and environment variables. It never
prints secret values, contacts Cloudflare, changes resources, or deploys.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse


REQUIRED_SETTINGS = (
    "FLASK_SECRET_KEY",
    "DISCORD_CLIENT_ID",
    "DISCORD_CLIENT_SECRET",
    "DISCORD_REDIRECT_URI",
    "PUBLIC_BASE_URL",
    "NEXUS_REQUIRE_SERVER_SIDE_SESSIONS",
    "NEXUS_SESSION_ACTIVE_KEY_VERSION",
    "NEXUS_SESSION_ENCRYPTION_KEY_V1",
    "NEXUS_SESSION_ENCRYPTION_KEY_V2",
    "NEXUS_BOT_SERVICE_URL",
    "NEXUS_BOT_SERVICE_KEY_ID",
    "NEXUS_BOT_SERVICE_HMAC_SECRET",
)

HEX_KEY_SETTINGS = (
    "NEXUS_SESSION_ENCRYPTION_KEY_V1",
    "NEXUS_SESSION_ENCRYPTION_KEY_V2",
    "NEXUS_BOT_SERVICE_HMAC_SECRET",
)

SECRET_SETTINGS = (
    "FLASK_SECRET_KEY",
    "DISCORD_CLIENT_SECRET",
    "NEXUS_SESSION_ENCRYPTION_KEY_V1",
    "NEXUS_SESSION_ENCRYPTION_KEY_V2",
    "NEXUS_BOT_SERVICE_HMAC_SECRET",
)


def _https_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        # urlparse raises for malformed authorities such as an unmatched IPv6
        # bracket. Treat invalid operator-supplied config as a failed check.
        return False
    try:
        # Accessing hostname/port forces urllib to validate malformed authority
        # details (for example non-numeric or out-of-range ports).
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and bool(hostname)
        # Reject any user-info delimiter, including an empty username
        # (https://@host), which parsed.username alone does not detect.
        and "@" not in parsed.netloc
        and not parsed.username
        and not parsed.password
        and (port is None or 1 <= port <= 65535)
        and not any(character.isspace() for character in value)
    )


def _https_origin(value: str) -> bool:
    """Accept an HTTPS origin without a path, query, or fragment."""
    if not _https_url(value):
        return False
    parsed = urlparse(value)
    return parsed.path in ("", "/") and not parsed.query and not parsed.fragment


def _same_https_origin(left: str, right: str) -> bool:
    """Return whether two already-validated HTTPS URLs share the same origin."""
    try:
        left_url = urlparse(left)
        right_url = urlparse(right)
        left_port = left_url.port or 443
        right_port = right_url.port or 443
    except ValueError:
        return False
    return (
        left_url.scheme == right_url.scheme == "https"
        and (left_url.hostname or "").lower() == (right_url.hostname or "").lower()
        and left_port == right_port
    )


def check_staging_readiness(config_path: Path, environ: dict[str, str]) -> list[str]:
    """Return actionable errors without exposing supplied environment values."""
    errors: list[str] = []
    config_path = Path(config_path)
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"Cannot read Wrangler JSONC config as JSON: {type(exc).__name__}"]

    if not isinstance(config, dict):
        return ["Wrangler config must be a JSON object."]

    plaintext_vars = config.get("vars", {})
    if not isinstance(plaintext_vars, dict):
        errors.append("Wrangler vars configuration must be a JSON object.")
    else:
        sensitive_var_names = sorted(
            name
            for name in plaintext_vars
            if isinstance(name, str)
            and (
                name in SECRET_SETTINGS
                or name.endswith(("_SECRET", "_TOKEN", "_PASSWORD", "_PRIVATE_KEY", "_API_KEY"))
            )
        )
        if sensitive_var_names:
            errors.append(
                "Sensitive settings must use Wrangler secrets, not plaintext vars: "
                + ", ".join(sensitive_var_names)
                + "."
            )

    if config.get("name") != "nexus-staging":
        errors.append("Wrangler Worker name must be nexus-staging.")
    if config.get("workers_dev") is not True:
        errors.append("Staging must deploy only to its workers.dev hostname.")
    if config.get("routes") or config.get("custom_domains"):
        errors.append("Staging config must not define production routes or custom domains.")
    if config.get("main") != "src/flask_app_worker.py":
        errors.append("Wrangler main must be src/flask_app_worker.py for the staged Flask app.")
    elif not (config_path.parent / "src" / "flask_app_worker.py").is_file():
        errors.append("The configured Flask Worker entrypoint file is missing: src/flask_app_worker.py.")
    compatibility_flags = config.get("compatibility_flags", [])
    if not isinstance(compatibility_flags, list) or "python_workers" not in compatibility_flags:
        errors.append("Wrangler config must enable the python_workers compatibility flag.")

    databases = config.get("d1_databases")
    if not isinstance(databases, list) or len(databases) != 1:
        errors.append("Exactly one D1 binding is required for staging.")
    else:
        database = databases[0]
        if not isinstance(database, dict):
            errors.append("The staging D1 binding entry must be a JSON object.")
        else:
            if database.get("database_name") != "nexus-staging":
                errors.append("The D1 database name must be nexus-staging.")
            if database.get("binding") != "DB":
                errors.append("The D1 binding must be named DB.")
            raw_id = database.get("database_id")
            if not isinstance(raw_id, str) or not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                raw_id,
            ) or raw_id == "00000000-0000-0000-0000-000000000000":
                errors.append("Replace the placeholder D1 database_id with the real staging database ID.")
            if database.get("migrations_dir") != "./migrations":
                errors.append("D1 migrations_dir must be ./migrations.")

    assets = config.get("assets", {})
    if not isinstance(assets, dict):
        errors.append("The Wrangler assets configuration must be a JSON object.")
        assets = {}
    if assets.get("binding") != "ASSETS":
        errors.append("Static assets must use the ASSETS binding.")
    assets_directory = assets.get("directory")
    if not isinstance(assets_directory, str) or not assets_directory.strip():
        errors.append("A static assets directory must be configured.")
    else:
        config_root = config_path.parent.resolve()
        assets_path = (config_root / assets_directory).resolve()
        try:
            assets_path.relative_to(config_root)
        except ValueError:
            errors.append("The configured static assets directory must stay inside the Cloudflare staging project.")
        else:
            if not assets_path.is_dir():
                errors.append("The configured static assets directory is missing.")
            else:
                required_assets = {
                    "Nexus.png": "favicon/logo",
                    "static/nexus.css": "versioned Nexus stylesheet",
                }
                for relative_path, description in required_assets.items():
                    asset_path = (assets_path / relative_path).resolve()
                    try:
                        asset_path.relative_to(assets_path)
                    except ValueError:
                        errors.append(
                            f"The staging asset must stay inside the configured assets directory: {relative_path}."
                        )
                        continue
                    if not asset_path.is_file():
                        errors.append(
                            f"The staging assets bundle is missing {description}: {relative_path}."
                        )
    config_root = config_path.parent.resolve()
    migrations_path = (config_root / "migrations").resolve()
    try:
        migrations_path.relative_to(config_root)
    except ValueError:
        errors.append(
            "The configured D1 migrations directory must stay inside the Cloudflare staging project."
        )
    else:
        if not migrations_path.is_dir():
            errors.append("The configured D1 migrations directory is missing.")
        else:
            migration_files = sorted(migrations_path.glob("*.sql"))
            if not migration_files:
                errors.append(
                    "The configured D1 migrations directory must contain at least one SQL migration file."
                )
            for migration_file in migration_files:
                resolved_migration = migration_file.resolve()
                try:
                    resolved_migration.relative_to(migrations_path)
                except ValueError:
                    errors.append(
                        "D1 migration files must stay inside the configured migrations directory: "
                        + migration_file.name
                        + "."
                    )
                    continue
                if not resolved_migration.is_file():
                    errors.append(
                        "The configured D1 migration file is missing: "
                        + migration_file.name
                        + "."
                    )

    for name in REQUIRED_SETTINGS:
        if not environ.get(name, "").strip():
            errors.append(f"Required staging setting is missing: {name}.")

    client_id = environ.get("DISCORD_CLIENT_ID", "")
    if client_id and not re.fullmatch(r"[1-9][0-9]{0,19}", client_id):
        errors.append("DISCORD_CLIENT_ID must be a positive decimal Discord application ID.")

    flask_secret = environ.get("FLASK_SECRET_KEY", "")
    if flask_secret and len(flask_secret) < 32:
        errors.append("FLASK_SECRET_KEY must contain at least 32 characters.")

    for name in HEX_KEY_SETTINGS:
        value = environ.get(name, "")
        if value and not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            errors.append(f"{name} must be exactly 32 bytes encoded as 64 hexadecimal characters.")

    values_to_names: dict[str, list[str]] = {}
    for name in SECRET_SETTINGS:
        value = environ.get(name, "").strip()
        if value:
            values_to_names.setdefault(value, []).append(name)
    for names in values_to_names.values():
        if len(names) > 1:
            errors.append(
                "Staging secrets must be unique; the following settings reuse a value: "
                + ", ".join(names)
                + "."
            )

    if environ.get("NEXUS_SESSION_ACTIVE_KEY_VERSION") != "2":
        errors.append("NEXUS_SESSION_ACTIVE_KEY_VERSION must be 2 for the current key-rotation setup.")
    if environ.get("NEXUS_REQUIRE_SERVER_SIDE_SESSIONS", "").lower() != "true":
        errors.append("NEXUS_REQUIRE_SERVER_SIDE_SESSIONS must be true.")
    for name in ("DISCORD_REDIRECT_URI", "PUBLIC_BASE_URL", "NEXUS_BOT_SERVICE_URL"):
        value = environ.get(name, "")
        if value and not _https_url(value):
            errors.append(f"{name} must be an HTTPS URL for staging.")

    bot_service_url = environ.get("NEXUS_BOT_SERVICE_URL", "")
    if bot_service_url and _https_url(bot_service_url) and not _https_origin(bot_service_url):
        errors.append(
            "NEXUS_BOT_SERVICE_URL must be an HTTPS origin without a path, query, or fragment."
        )

    redirect_uri = environ.get("DISCORD_REDIRECT_URI", "")
    public_base_url = environ.get("PUBLIC_BASE_URL", "")
    if (
        _https_url(redirect_uri)
        and _https_url(public_base_url)
        and not _same_https_origin(redirect_uri, public_base_url)
    ):
        errors.append(
            "DISCORD_REDIRECT_URI must use the same HTTPS origin as PUBLIC_BASE_URL."
        )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "wrangler.staging.jsonc",
    )
    args = parser.parse_args()
    errors = check_staging_readiness(args.config, dict(os.environ))
    if errors:
        print("Cloudflare staging preflight: NOT READY")
        for error in errors:
            print(f"- {error}")
        return 1
    print("Cloudflare staging preflight: READY")
    print("Configuration and required settings are present; no deployment was performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
