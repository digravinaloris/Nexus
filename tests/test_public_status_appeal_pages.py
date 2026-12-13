"""Public status and ban appeal page presentation contracts."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_public_status_page_keeps_existing_live_context():
    template = (ROOT / "templates" / "status_page.html").read_text(encoding="utf-8")
    for field in ("online", "guild_count", "latency_ms", "uptime"):
        assert field in template
    assert "All systems operational" in template
    assert "Bot is offline" in template


def test_public_appeal_form_preserves_post_contract_and_limits():
    template = (ROOT / "templates" / "appeal_form.html").read_text(encoding="utf-8")
    assert '<form method="POST"' in template
    assert 'name="appeal_text"' in template
    assert 'maxlength="1000"' in template
    assert "required" in template
    assert "{{ case_id }}" in template
    assert "{{ ban_reason }}" in template


def test_public_appeal_result_pages_keep_existing_context():
    status = (ROOT / "templates" / "appeal_status.html").read_text(encoding="utf-8")
    done = (ROOT / "templates" / "appeal_done.html").read_text(encoding="utf-8")
    invalid = (ROOT / "templates" / "appeal_invalid.html").read_text(encoding="utf-8")
    assert "{{ title }}" in status and "{{ message }}" in status
    assert "{{ case_id }}" in done
    assert "Link not found" in invalid


def test_public_pages_use_shared_responsive_styles():
    layout = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8") + "\n" + (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert ".public-status-page" in layout
    assert ".public-appeal-form" in layout
    assert "@media (max-width: 520px)" in layout
    assert "linear-gradient" not in layout



def test_public_status_page_stacks_metrics_on_very_narrow_screens():
    template = (ROOT / "templates" / "status_page.html").read_text(encoding="utf-8")
    assert "@media (max-width: 380px)" in template
    assert ".status-page-card .public-status-grid { grid-template-columns: minmax(0, 1fr);" in template
    assert ".status-page-card .public-status-metric" in template
    assert "max-height: 560px" in template
