"""Theme accent consistency contracts for interactive dashboard states."""
from pathlib import Path
import re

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


def test_color_mix_percentages_stay_within_valid_css_range():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    assert "1200%" not in css
    assert "2500%" not in css
    assert "3500%" not in css
    assert "4000%" not in css
    assert "400%" not in css
    assert ".panel.danger { border-color: color-mix(in srgb, var(--raspberry) 35%, transparent); }" in css


def test_every_color_mix_percentage_is_valid():
    css = (ROOT / "static" / "nexus.css").read_text(encoding="utf-8")
    percentages = [
        float(value)
        for line in css.splitlines()
        if "color-mix(" in line
        for value in re.findall(r"(?<![\\w.-])(\\d+(?:\\.\\d+)?)%", line)
    ]
    assert percentages
    assert all(0 <= value <= 100 for value in percentages)
