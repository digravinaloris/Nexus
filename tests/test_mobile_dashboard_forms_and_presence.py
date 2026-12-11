"""Regression contracts for mobile dashboard forms and presence polling."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_guild_dashboard_uses_mobile_sized_controls_and_pauses_presence_polling():
    page = (ROOT / "templates" / "dashboard_guild.html").read_text(encoding="utf-8")
    assert ".guild-overview .cmd-check{min-height:44px" in page
    assert ".guild-overview .open-ticket-row a{min-height:44px" in page
    assert "let presenceBusy = false;" in page
    assert "document.addEventListener('visibilitychange'" in page
    assert "if (document.hidden || presenceBusy) return;" in page
    assert "window.setTimeout(pollPresence, 10000)" in page
    assert "setInterval(pollPresence" not in page


def test_presence_username_is_serialized_safely_for_javascript():
    page = (ROOT / "templates" / "dashboard_guild.html").read_text(encoding="utf-8")
    assert "{{ (user.global_name or user.username)|tojson }}" in page


def test_case_history_controls_remain_usable_on_small_touch_screens():
    page = (ROOT / "templates" / "cases.html").read_text(encoding="utf-8")
    assert ".cases-toolbar select, .cases-toolbar input { margin:0; min-height:44px; }" in page
    assert ".cases-toolbar select, .cases-toolbar input { width:100%; min-height:46px; }" in page


def test_appeal_decision_buttons_keep_mobile_touch_targets():
    page = (ROOT / "templates" / "appeals_review.html").read_text(encoding="utf-8")
    assert ".appeals-page .appeal-actions button { min-height:44px; }" in page
    assert ".appeals-page .appeal-actions button { min-height:46px; }" in page
    assert "url_for('dash_appeal_accept'" in page
    assert "url_for('dash_appeal_deny'" in page
