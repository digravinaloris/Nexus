"""Contract checks for the settings page section navigation."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_settings_page_links_to_existing_sections():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    for section in (
        "automod",
        "protection",
        "channels",
        "quarantine",
        "verification",
        "lists",
    ):
        assert f'href="#sec-{section}"' in template
        assert f'id="sec-{section}"' in template
    assert "{% if is_owner %}<a href=\"#sec-language\"" in template
    assert 'id="sec-language"' in template


def test_settings_section_navigation_is_accessible_and_responsive():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert 'aria-label="{{ \'Settings sections\'' in template
    assert ".settings-jump-nav" in layout
    assert "repeat(auto-fit, minmax(150px, 1fr))" in layout
    assert "focus-visible" in layout


def test_settings_forms_keep_existing_csrf_protection():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    assert 'name="csrf_token"' in template
    assert "dash_settings_save" in template
