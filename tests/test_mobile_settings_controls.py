"""Regression contracts for mobile dashboard settings controls."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_settings_inputs_and_selects_have_mobile_friendly_dimensions():
    page = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    assert '.settings-page .field input:not([type="checkbox"])' in page
    assert ".settings-page .field select" in page
    assert ".settings-page form > select" in page
    assert "min-height:44px" in page
    assert "box-sizing:border-box" in page
    assert "width:100%" in page


def test_settings_textareas_and_checkbox_controls_remain_accessible():
    page = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    assert ".settings-page .field textarea { min-height:120px; resize:vertical; }" in page
    assert ".settings-page .cmd-check { min-height:44px; align-items:center; }" in page
    assert ".settings-page input[type=\"checkbox\"] { width:20px; height:20px;" in page


def test_settings_navigation_uses_scrollable_mobile_sections_without_wrapping():
    page = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    assert ".settings-page .settings-jump-nav" in page
    assert "flex-wrap:nowrap" in page
    assert "overflow-x:auto" in page
    assert "scroll-snap-type:x proximity" in page
    assert ".settings-page form > button { width:100%; }" in page


def test_settings_save_forms_and_existing_sections_are_unchanged():
    page = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    assert page.count('data-nexus-async method="POST"') == 7
    assert "url_for('dash_settings_save'" in page
    assert 'name="csrf_token" value="{{ csrf_token }}"' in page
    for section in ("automod", "protection", "channels", "quarantine", "verification", "lists", "language"):
        assert "section='" + section + "'" in page
