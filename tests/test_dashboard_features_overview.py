"""Contract checks for the dashboard feature overview and mobile controls."""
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


def test_feature_switches_have_mobile_friendly_touch_targets():
    template = (ROOT / "templates" / "features.html").read_text(encoding="utf-8")
    assert ".feature-settings-panel label.switch" in template
    assert "width: 56px;" in template
    assert "height: 44px;" in template
    assert "top: 9px;" in template
    assert "bottom: 9px;" in template


def test_feature_overview_stacks_on_narrow_screens():
    template = (ROOT / "templates" / "features.html").read_text(encoding="utf-8")
    assert "@media (max-width: 560px)" in template
    assert "grid-template-columns: minmax(0, 1fr);" in template
