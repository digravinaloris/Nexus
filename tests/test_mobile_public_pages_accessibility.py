"""Mobile accessibility contracts for public appeal and verification pages."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_public_appeal_controls_have_mobile_friendly_targets():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8")
    assert ".public-appeal-form label { display: block;" in layout
    assert ".public-appeal-form textarea { display: block; width: 100%;" in layout
    assert "min-height: 160px" in layout
    assert ".public-appeal-form button { width: 100%; min-height: 48px;" in layout
    assert ".public-appeal-form textarea:focus-visible" in layout


def test_turnstile_widget_can_scroll_on_narrow_screens():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8")
    assert ".public-verify-widget { display: flex; width: 100%; min-width: 0;" in layout
    assert ".public-verify-widget .cf-turnstile { max-width: 100%; }" in layout
    assert "justify-content: flex-start; overflow-x: auto; overscroll-behavior-x: contain;" in layout
    assert ".public-verify-form button { width: 100%; min-height: 48px;" in layout


def test_public_forms_keep_existing_post_and_provider_contracts():
    appeal = (ROOT / "templates" / "appeal_form.html").read_text(encoding="utf-8")
    verify = (ROOT / "templates" / "verify.html").read_text(encoding="utf-8")
    assert '<form method="POST" class="public-appeal-form">' in appeal
    assert 'name="appeal_text"' in appeal
    assert 'maxlength="1000"' in appeal
    assert '<form method="POST" class="public-verify-form">' in verify
    assert 'class="cf-turnstile"' in verify
    assert 'data-sitekey="{{ site_key }}"' in verify
