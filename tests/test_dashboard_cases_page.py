"""Contract checks for the dashboard case history presentation."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_cases_page_keeps_existing_server_data_and_type_filter():
    page = (ROOT / "templates" / "cases.html").read_text(encoding="utf-8")
    assert "for c in cases" in page
    assert "c.case_id" in page
    assert "c.type" in page
    assert "c.timestamp" in page
    assert "c.user_id" in page
    assert "c.reason" in page
    assert 'name="type"' in page
    assert "filter_type" in page


def test_cases_page_adds_client_search_and_empty_states():
    page = (ROOT / "templates" / "cases.html").read_text(encoding="utf-8")
    assert 'type="search"' in page
    assert "data-case-search" in page
    assert "data-case-item" in page
    assert "data-case-no-results" in page
    assert "cases_empty" in page


def test_cases_page_is_responsive_accessible_and_gradient_free():
    page = (ROOT / "templates" / "cases.html").read_text(encoding="utf-8")
    assert 'aria-label=' in page
    assert "datetime=" in page
    assert "@media(max-width:640px)" in page
    assert "prefers-reduced-motion:reduce" in page
    assert "linear-gradient(" not in page
    assert "radial-gradient(" not in page
