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


def test_template_import_uses_dedicated_command_role_mutations():
    dashboard = (ROOT / "web" / "dashboard.py").read_text(encoding="utf-8")
    handler = dashboard.split("def dash_template_import(", 1)[1].split(
        "@routes.route(\"/dashboard/theme/", 1
    )[0]
    assert "service.api_update_config" not in handler
    assert "service.dashboard_add_command_role" in handler
    assert "service.dashboard_remove_command_role" in handler


def test_template_import_skips_owner_only_role_changes_for_admins():
    dashboard = (ROOT / "web" / "dashboard.py").read_text(encoding="utf-8")
    handler = dashboard.split("def dash_template_import(", 1)[1].split(
        '@routes.route("/dashboard/theme/', 1
    )[0]
    owner_guard = handler.index("if dash_is_owner(guild):")
    add_operation = handler.index("service.dashboard_add_command_role")
    remove_operation = handler.index("service.dashboard_remove_command_role")
    assert owner_guard < add_operation
    assert owner_guard < remove_operation
    assert "command-role mappings were skipped" in handler


def test_marketplace_uses_responsive_existing_theme_tokens():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".template-marketplace-grid" in css
    assert ".template-role-row" in css
    assert "@media(max-width:560px)" in css
    assert "var(--surface-2)" in css
    assert "linear-gradient" not in css


def test_template_marketplace_controls_have_mobile_touch_targets():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".template-import-link{min-height:44px;" in css
    assert ".template-marketplace-toolbar input{min-height:44px}" in css
    assert ".template-code-panel input,.template-code-panel button{min-height:44px;" in css
    assert ".template-role-target select{width:100%;min-height:44px;" in css
    assert ".template-import-actions>*{min-height:44px;" in css


def test_template_code_import_form_stacks_without_overflow_on_mobile():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".template-code-panel form{width:100%;flex-direction:column;align-items:stretch}" in css
    assert ".template-code-panel input,.template-code-panel button{width:100%}" in css
