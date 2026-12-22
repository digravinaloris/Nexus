"""Regression guard for the temporary Pillow ImageMath advisory exception."""

from pathlib import Path
import re


def test_application_sources_do_not_use_pillow_imagemath():
    root = Path(__file__).resolve().parents[1]
    excluded = {".git", ".venv", "venv", "__pycache__", "tests"}
    pattern = re.compile(r"\bImageMath\b|_imagingmath|\blambda_eval\b")
    offenders = []
    for path in root.rglob("*.py"):
        if any(part in excluded for part in path.parts):
            continue
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if pattern.search(source):
            offenders.append(path.relative_to(root).as_posix())
    assert not offenders, (
        "Pillow ImageMath usage invalidates the temporary CVE-2026-137940 "
        f"reachability exception: {', '.join(sorted(offenders))}"
    )
