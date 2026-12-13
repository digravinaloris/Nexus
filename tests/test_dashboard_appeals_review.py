from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_appeals_review_has_searchable_accessible_cards():
    template = (ROOT / "templates" / "appeals_review.html").read_text(encoding="utf-8")
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")

    assert 'id="appeals-search"' in template
    assert 'id="appeals-count" aria-live="polite"' in template
    assert 'data-search=' in template
    assert 'id="appeals-no-results"' in template
    assert ".appeal-card" in layout
    assert ".appeals-toolbar" in layout


def test_appeal_decision_forms_keep_existing_routes_and_csrf():
    template = (ROOT / "templates" / "appeals_review.html").read_text(encoding="utf-8")

    assert "url_for('dash_appeal_accept'" in template
    assert "url_for('dash_appeal_deny'" in template
    assert template.count('name="csrf_token" value="{{ csrf_token }}"') == 2


def test_appeals_page_uses_existing_appeal_context():
    template = (ROOT / "templates" / "appeals_review.html").read_text(encoding="utf-8")

    for field in ("appeals", "a.case_id", "a.user_name", "a.user_id", "a.ban_reason", "a.appeal_text"):
        assert field in template
