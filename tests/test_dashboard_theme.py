"""Regression checks for the production dashboard's approved visual foundation."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dashboard_defaults_to_true_oled_black_and_blue_accents():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert "--ink: #000000" in layout
    assert "--surface: #000000" in layout
    assert "--surface-2: #080808" in layout
    assert "--raspberry: #3b82f6" in layout
    assert "--lime: #60a5fa" in layout


def test_dashboard_keeps_a_readable_light_theme():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    light_theme = layout.split('html[data-theme="light"]', 1)[1].split("}", 1)[0]
    assert "color-scheme: light" in light_theme
    assert "--ink: #f4f5f8" in light_theme
    assert "--raspberry: #2563eb" in light_theme


def test_dashboard_keeps_csrf_protected_language_switcher():
    dashboard = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    assert "lang_code='en'" in dashboard
    assert "lang_code='fr'" in dashboard
    assert dashboard.count('name="csrf_token"') >= 2
