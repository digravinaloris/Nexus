"""Mobile login page layout regression contracts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_login_identity_and_server_names_can_wrap_on_narrow_screens():
    page = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
    assert ".login-user > div { min-width:0; overflow-wrap:anywhere; }" in page
    assert ".login-server > span:first-child { min-width:0; overflow-wrap:anywhere; }" in page
    assert ".login-server strong { overflow-wrap:anywhere; }" in page


def test_login_server_rows_keep_mobile_touch_target_and_visible_focus():
    page = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
    assert ".login-server { min-height:52px; }" in page
    assert ".login-server:focus-visible, .discord-login:focus-visible" in page
    assert "outline-offset:3px;" in page


def test_login_responsive_layout_and_existing_oauth_entrypoint_are_preserved():
    page = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
    assert "@media(max-width:760px)" in page
    assert "@media(max-width:420px)" in page
    assert "url_for('dash_login_discord')" in page
    assert "url_for('dash_guild_page', guild_id=guild.id)" in page
