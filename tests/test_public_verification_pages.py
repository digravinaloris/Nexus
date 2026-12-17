"""Public verification page presentation contracts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_verification_form_preserves_turnstile_and_post_contract():
    template = (ROOT / "templates" / "verify.html").read_text(encoding="utf-8")
    assert '<form method="POST"' in template
    assert 'class="cf-turnstile"' in template
    assert 'data-sitekey="{{ site_key }}"' in template
    assert 'data-theme="auto"' in template
    assert "challenges.cloudflare.com/turnstile/v0/api.js" in template
    assert 'name="referrer"' in template
    assert "{{ guild_name }}" in template
    assert "{{ attempts_left }}" in template
    assert "{{ error }}" in template


def test_verification_result_keeps_dynamic_context_and_referrer_policy():
    template = (ROOT / "templates" / "verify_message.html").read_text(encoding="utf-8")
    assert "{{ title }}" in template
    assert "{{ message }}" in template
    assert 'name="referrer"' in template


def test_verification_pages_use_responsive_oled_styles():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".public-verify-page" in layout
    assert ".public-verify-card" in layout
    assert "@media (max-width: 520px)" in layout
    assert "linear-gradient" not in layout
