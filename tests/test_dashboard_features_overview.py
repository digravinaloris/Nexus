"""Contract checks for the dashboard feature overview."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_feature_overview_uses_live_feature_state():
    template = (ROOT / "templates" / "features.html").read_text(encoding="utf-8")
    assert "feature_counts.enabled" in template
    assert "feature_counts.total" in template
    assert "row.enabled" in template
    assert "role=\"progressbar\"" in template
    assert "feat__{{ row.key }}" in template


def test_feature_form_keeps_existing_post_target_and_csrf():
    template = (ROOT / "templates" / "features.html").read_text(encoding="utf-8")
    assert "dash_features_page" in template
    assert 'name="csrf_token"' in template
    assert 'method="POST"' in template
