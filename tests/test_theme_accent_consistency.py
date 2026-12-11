"""Theme accent consistency contracts for interactive dashboard states."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_focus_and_stop_states_use_the_active_theme_accent():
    css = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8")
    assert "box-shadow: 0 0 0 3px color-mix(in srgb, var(--raspberry) 12%, transparent);" in css
    assert "border: 1px solid color-mix(in srgb, var(--raspberry) 40%, transparent);" in css
    assert "box-shadow: 0 0 0 3px color-mix(in srgb, var(--raspberry) 25%, transparent);" in css


def test_legacy_hard_coded_pink_accent_is_not_used_for_interaction_states():
    css = (ROOT / "templates" / "_layout.html").read_text(encoding="utf-8")
    assert "rgba(255,95,143" not in css
