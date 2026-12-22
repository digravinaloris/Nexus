"""Contract checks for the production dashboard navigation shell."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_dashboard_shell_uses_existing_flask_endpoints():
    template = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    for endpoint in (
        "dash_home",
        "dash_guild_page",
        "dash_cases_page",
        "dash_appeals_page",
        "dash_template_marketplace",
        "dash_features_page",
        "dash_settings_page",
    ):
        assert "url_for('" + endpoint + "'" in template


def test_dashboard_shell_keeps_language_and_theme_forms_csrf_protected():
    template = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    assert "dash_set_lang" in template
    assert "dash_set_theme" in template
    assert template.count('name="csrf_token"') >= 4
    assert "dash_logout" in template


def test_dashboard_shell_has_mobile_navigation_and_accessibility_hooks():
    template = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert 'aria-controls="nexus-dashboard-sidebar"' in template
    assert "aria-expanded=" in template
    assert "toggleNexusSidebar" in template
    assert "@media (max-width: 760px)" in layout
    assert "prefers-reduced-motion" in layout


def test_dashboard_ticket_links_isolate_new_tabs():
    template = (ROOT / "templates" / "dashboard_guild.html").read_text(encoding="utf-8")
    ticket_link = 'target="_blank" rel="noopener noreferrer"'
    assert ticket_link in template
