"""Contract checks for the dashboard calendar presentation."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_calendar_page_keeps_existing_post_actions_and_csrf():
    page = (ROOT / "templates" / "calendar_dashboard.html").read_text(encoding="utf-8")
    assert 'name="csrf_token"' in page
    assert 'name="action" value="settings"' in page
    assert 'name="action" value="create"' in page
    assert 'name="action" value="delete"' in page
    assert 'name="action" value="manager"' in page
    assert 'name="manager_action" value="add"' in page
    assert 'name="manager_action" value="remove"' in page
    assert 'name="event_id"' in page


def test_calendar_page_uses_existing_event_and_manager_data():
    page = (ROOT / "templates" / "calendar_dashboard.html").read_text(encoding="utf-8")
    for value in ("timezone_name", "channels", "roles", "events", "event.title",
                  "event.display_when", "event.id_str", "event.role_id", "manager_roles",
                  "is_owner"):
        assert value in page


def test_calendar_page_search_and_empty_state_are_functional():
    page = (ROOT / "templates" / "calendar_dashboard.html").read_text(encoding="utf-8")
    assert 'type="search"' in page
    assert "data-calendar-search" in page
    assert "data-calendar-event" in page
    assert "data-calendar-no-results" in page
    assert "addEventListener('input'" in page


def test_calendar_page_is_responsive_accessible_and_gradient_free():
    page = (ROOT / "templates" / "calendar_dashboard.html").read_text(encoding="utf-8")
    assert 'aria-labelledby="calendar-settings-heading"' in page
    assert 'aria-labelledby="calendar-upcoming-heading"' in page
    assert "@media (max-width: 720px)" in page
    assert "@media (max-width: 480px)" in page
    assert "prefers-reduced-motion: reduce" in page
    assert "linear-gradient(" not in page
    assert "radial-gradient(" not in page
