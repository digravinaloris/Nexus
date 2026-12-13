"""Contract checks for the live dashboard server selector."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_server_selector_uses_real_guild_data_and_existing_route():
    page = (ROOT / "templates" / "dashboard_list.html").read_text(encoding="utf-8")
    assert "for g in guilds" in page
    assert "g.name" in page
    assert "g.id" in page
    assert "url_for('dash_guild_page', guild_id=g.id)" in page
    assert "guilds|length" in page


def test_server_selector_search_is_client_side_and_accessible():
    page = (ROOT / "templates" / "dashboard_list.html").read_text(encoding="utf-8")
    assert 'type="search"' in page
    assert 'aria-label=' in page
    assert "data-server-search" in page
    assert "server-picker-no-results" in page


def test_server_selector_has_responsive_grid_and_no_gradients():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".server-picker-grid" in layout
    assert "@media (max-width: 640px)" in layout
    assert "grid-template-columns: minmax(0, 1fr)" in layout
    assert "linear-gradient(" not in layout
    assert "radial-gradient(" not in layout
