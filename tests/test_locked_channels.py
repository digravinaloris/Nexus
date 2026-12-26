"""Regression tests for locked-channel output formatting."""
import datetime

from services.locked_channels import build_locked_channel_lines


def test_build_locked_channel_lines_formats_text_and_voice_channels():
    locked_at = datetime.datetime(2026, 12, 26, 12, 30, tzinfo=datetime.timezone.utc)
    lines = build_locked_channel_lines([
        {
            "channel_id": "123",
            "channel_name": "general",
            "channel_type": "text",
            "locked_at": locked_at,
            "locked_by": "456",
        },
        {
            "channel_id": "789",
            "channel_name": "Lounge",
            "channel_type": "voice",
            "locked_by": "999",
        },
    ])

    assert len(lines) == 2
    assert lines[0].startswith("# **general** (<#123>)")
    assert "ID `456`" in lines[0]
    assert "2026-12-26 12:30 UTC" in lines[0]
    assert lines[1].startswith("🔊 **Lounge** (<#789>)")
    assert "ID `999`" in lines[1]
    assert "Unknown" in lines[1]


def test_build_locked_channel_lines_handles_empty_input():
    assert build_locked_channel_lines([]) == []
