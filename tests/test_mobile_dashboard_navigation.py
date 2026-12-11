"""Mobile dashboard navigation accessibility and touch-target contracts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_mobile_navigation_controls_have_comfortable_touch_targets():
    css = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8")
    assert ".dashboard-nav-link { display: flex; align-items: center; gap: 12px; min-height: 44px;" in css
    assert ".sidebar-toggle { display: none; flex: 0 0 auto; width: 44px; height: 44px; min-height: 44px;" in css
    assert "button, .btn, .dashboard-nav-link { min-height: 44px; }" in css
    assert ".dashboard-main .lang-switch button, .dashboard-main .logout { min-height: 44px; }" in css


def test_mobile_drawer_locks_background_scroll_and_inerts_main_content():
    template = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    assert "document.body.style.overflow = 'hidden';" in template
    assert "main.inert = true;" in template
    assert "document.body.style.overflow = nexusPreviousBodyOverflow;" in template
    assert "main.inert = false;" in template


def test_mobile_drawer_traps_focus_and_closes_with_escape():
    template = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    assert "if (event.key === 'Escape')" in template
    assert "event.key !== 'Tab'" in template
    assert "last.focus();" in template
    assert "first.focus();" in template
    assert "toggle.focus();" in template


def test_mobile_drawer_releases_when_viewport_returns_to_desktop():
    template = (ROOT / "templates" / "_dashboard.html").read_text(encoding="utf-8")
    assert "window.matchMedia('(min-width: 761px)')" in template
    assert "toggleNexusSidebar(false, false)" in template
