"""Stage the reviewed Flask import closure and runtime assets for Worker tests.

This script deliberately copies an allowlist instead of the repository root.
Static files are copied to the staged Flask tree and Wrangler public assets.
It does not change the active Worker entrypoint or deploy anything.
"""
from __future__ import annotations

import shutil
from pathlib import Path

# Only modules imported by create_web_app() and its route dependency closure.
# Bot-host adapters (Discord, MongoDB, Waitress) are intentionally excluded.
SOURCE_FILES = (
    "web/__init__.py",
    "web/app_factory.py",
    "web/auth.py",
    "web/bot_service.py",
    "web/csrf.py",
    "web/dashboard.py",
    "web/dashboard_utils.py",
    "web/github_webhook.py",
    "web/oauth_utils.py",
    "web/public.py",
    "web/routing.py",
    "web/template_transport.py",
    "web/verify.py",
    "localization/__init__.py",
    "localization/i18n.py",
    "audit_helpers/__init__.py",
    "audit_helpers/export_utils.py",
    "audit_helpers/visuals.py",
    "catalogs/__init__.py",
    "catalogs/commands.py",
    "catalogs/features.py",
    "helpers/__init__.py",
    "helpers/utils.py",
    "security/__init__.py",
    "security/turnstile.py",
    "nexus_logging/__init__.py",
    "nexus_logging/jsonlog.py",
)
ASSET_DIRECTORIES = ("templates", "locales", "static")
ASSET_FILES = ("Nexus.png",)
PACKAGE_DIRECTORIES = (
    "web",
    "localization",
    "audit_helpers",
    "catalogs",
    "helpers",
    "security",
    "nexus_logging",
)


def stage_flask_source(repository_root: Path, worker_source: Path) -> tuple[Path, ...]:
    """Copy allowlisted source/assets into Worker src/ and public/ static assets."""
    repository_root = Path(repository_root).resolve()
    worker_source = Path(worker_source).resolve()
    worker_source.mkdir(parents=True, exist_ok=True)

    for name in (*PACKAGE_DIRECTORIES, *ASSET_DIRECTORIES):
        target = worker_source / name
        if target.exists():
            shutil.rmtree(target)
    for name in ASSET_FILES:
        target = worker_source / name
        if target.exists():
            target.unlink()

    copied: list[Path] = []
    for relative in SOURCE_FILES:
        source = repository_root / relative
        if not source.is_file():
            raise FileNotFoundError(f"Required Flask source file is missing: {relative}")
        destination = worker_source / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied.append(destination)

    for name in ASSET_DIRECTORIES:
        source_dir = repository_root / name
        if not source_dir.is_dir():
            raise FileNotFoundError(f"Required Flask asset directory is missing: {name}")
        destination_dir = worker_source / name
        shutil.copytree(source_dir, destination_dir)
        copied.extend(path for path in destination_dir.rglob("*") if path.is_file())
        if name == "static":
            # The CPython staged-app smoke reads src/static directly; the
            # Workers WSGI runtime serves the same allowlisted bundle through
            # the explicit ASSETS binding under public/static.
            public_asset_dir = worker_source.parent / "public" / "static"
            if public_asset_dir.exists():
                shutil.rmtree(public_asset_dir)
            public_asset_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(source_dir, public_asset_dir)
            copied.extend(path for path in public_asset_dir.rglob("*") if path.is_file())

    for name in ASSET_FILES:
        source = repository_root / name
        if not source.is_file():
            raise FileNotFoundError(f"Required Flask asset is missing: {name}")
        destination = worker_source / name
        shutil.copy2(source, destination)
        copied.append(destination)

        # The Worker fetches the favicon from the ASSETS binding at the
        # public root, alongside public/static/nexus.css. Keep both paths in
        # the same generated bundle used by the dedicated staging config.
        public_destination = worker_source.parent / "public" / name
        public_destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, public_destination)
        copied.append(public_destination)

    return tuple(sorted(copied))


if __name__ == "__main__":
    repository_root = Path(__file__).resolve().parents[2]
    worker_source = Path(__file__).resolve().parents[1] / "src"
    staged = stage_flask_source(repository_root, worker_source)
    print(f"Staged {len(staged)} Flask source and asset files into {worker_source}")
