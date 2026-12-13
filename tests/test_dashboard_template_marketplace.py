"""Dashboard template marketplace presentation contracts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_marketplace_preserves_routes_and_existing_template_fields():
    page = (ROOT / "templates" / "template_marketplace.html").read_text(encoding="utf-8")
    assert "url_for('dash_guild_page', guild_id=guild_id)" in page
    assert "url_for('dash_template_import', guild_id=guild_id, code=tpl.code)" in page
    assert "tpl.created_guild_name" in page
    assert "tpl.feature_toggle_count" in page
    assert "tpl.command_role_count" in page
    assert 'method="GET"' in page


def test_import_preserves_post_csrf_and_role_mapping_names():
    page = (ROOT / "templates" / "template_import.html").read_text(encoding="utf-8")
    assert 'method="POST"' in page
    assert 'name="csrf_token" value="{{ csrf_token }}"' in page
    assert 'name="map__{{ loop.index0 }}"' in page
    assert "{{ role.id }}" in page
    assert "{{ role.name }}" in page


def test_marketplace_uses_responsive_existing_theme_tokens():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".template-marketplace-grid" in css
    assert ".template-role-row" in css
    assert "@media(max-width:560px)" in css
    assert "var(--surface-2)" in css
    assert "linear-gradient" not in css
