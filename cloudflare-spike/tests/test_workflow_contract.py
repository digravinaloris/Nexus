"""Guard the dedicated Cloudflare Worker CI workflow against accidental omissions."""

from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "cloudflare-spike.yml"


def test_cloudflare_spike_workflow_exists_and_runs_for_main_prs_and_pushes():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "name: Cloudflare Worker Spike" in workflow
    assert "pull_request:" in workflow
    assert "push:" in workflow
    assert "branches: [main]" in workflow
    assert '      - "cloudflare-spike/**"' in workflow


def test_cloudflare_spike_workflow_keeps_all_validation_stages():
    workflow = WORKFLOW.read_text(encoding="utf-8")
    required_commands = (
        "uv run python -m unittest discover -s tests -p 'test_*.py'",
        "uv run python scripts/stage_flask_app.py",
        "uv run python scripts/smoke_staged_flask_app.py",
        "uv run python scripts/smoke_test.py",
        "uv run python scripts/smoke_flask_wsgi.py",
        "uv run pywrangler dev",
    )
    for command in required_commands:
        assert command in workflow, f"Cloudflare CI missing required validation command: {command}"
