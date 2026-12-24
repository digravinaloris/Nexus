from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_settings_page_uses_responsive_layout_hooks():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")

    assert 'class="wrap settings-page"' in template
    assert template.count('class="panel settings-panel"') >= 6
    assert 'class="row settings-fields"' in template
    assert ".settings-page .settings-fields" in layout
    assert "@media (max-width: 760px)" in layout


def test_settings_forms_keep_existing_endpoints_and_csrf():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")

    assert "url_for('dash_settings_save'" in template
    assert 'name="csrf_token" value="{{ csrf_token }}"' in template
    for section in ("automod", "protection", "channels", "quarantine", "verification", "lists", "language"):
        assert "section='" + section + "'" in template


def test_settings_navigation_targets_existing_sections():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")

    for section in ("automod", "protection", "channels", "quarantine", "verification", "lists", "language"):
        assert 'id="sec-' + section + '"' in template


def test_dashboard_forms_use_async_saves_and_refined_controls():
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    dashboard = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")

    assert template.count("data-nexus-async") == 7
    assert "X-Nexus-Async" in dashboard
    assert "nexus-action-toast" in dashboard
    assert 'input[type="search"]' in layout
    assert "color-mix(in srgb, var(--raspberry) 20%, transparent)" in layout
    assert "button.is-loading" in layout


def test_dashboard_settings_writes_use_only_dedicated_bot_service_operations():
    dashboard = (ROOT / "web" / "dashboard.py").read_text(encoding="utf-8")

    assert "api_update_config" not in dashboard
    assert "dashboard_update_numeric_settings" in dashboard
    assert "dashboard_update_resource_settings" in dashboard
    template = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
    assert "safe_for_assignment" in template
