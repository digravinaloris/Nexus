from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_template_marketplace_has_searchable_responsive_cards():
    template = (ROOT / "templates" / "template_marketplace.html").read_text(encoding="utf-8")
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8")

    assert 'id="template-search"' in template
    assert 'id="template-count" aria-live="polite"' in template
    assert 'data-search=' in template
    assert 'id="template-no-results"' in template
    assert ".template-marketplace-grid" in layout
    assert "@media (max-width: 640px)" in layout


def test_template_marketplace_keeps_existing_import_routes_and_code_flow():
    template = (ROOT / "templates" / "template_marketplace.html").read_text(encoding="utf-8")

    assert "url_for('dash_template_import', guild_id=guild_id, code=tpl.code)" in template
    assert "url_for('dash_template_import', guild_id=guild_id, code='_')" in template
    assert 'id="code-input"' in template
    assert "tpl.created_at.strftime('%Y-%m-%d')" in template


def test_template_import_preserves_role_mapping_and_csrf_contract():
    template = (ROOT / "templates" / "template_import.html").read_text(encoding="utf-8")

    assert 'name="csrf_token" value="{{ csrf_token }}"' in template
    assert 'name="map__{{ loop.index0 }}"' in template
    assert 'value="{{ role.id }}"' in template
    assert "{{ tpl.name }}" in template
    assert "{{ tpl.created_guild_name }}" in template
    assert "distinct_names" in template
