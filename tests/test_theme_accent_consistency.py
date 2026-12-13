"""Theme accent consistency contracts for interactive dashboard states."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_focus_and_stop_states_use_the_active_theme_accent():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert "box-shadow: 0 0 0 3px color-mix(in srgb, var(--raspberry) 12%, transparent);" in css
    assert "border: 1px solid color-mix(in srgb, var(--raspberry) 40%, transparent);" in css
    assert ".switch input:focus-visible + .slider { outline: 2px solid var(--raspberry);" in css


def test_interaction_states_no_longer_use_the_legacy_pink_accent():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert "box-shadow: 0 0 0 3px rgba(255,95,143" not in css
    assert "border: 1px solid rgba(255,95,143" not in css
