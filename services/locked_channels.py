"""Formatting helpers for locked-channel command output."""


def build_locked_channel_lines(locked_channels):
    """Format persisted lock records as compact, pagination-friendly lines."""
    lines = []
    for doc in locked_channels:
        channel_id = str(doc.get("channel_id", "unknown"))
        channel_name = doc.get("channel_name", "unknown")
        channel_type = doc.get("channel_type", "text")
        icon = "🔊" if channel_type == "voice" else "#"
        locked_at = doc.get("locked_at")
        locked_at_str = (
            locked_at.strftime("%Y-%m-%d %H:%M UTC")
            if hasattr(locked_at, "strftime")
            else "Unknown"
        )
        locked_by = doc.get("locked_by", "unknown")
        lines.append(
            f"{icon} **{channel_name}** (<#{channel_id}>) — "
            f"locked by ID `{locked_by}` on {locked_at_str}"
        )
    return lines
