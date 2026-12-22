"""Regression guard for exception details in operational logs."""

import re
from pathlib import Path


def test_main_operational_logs_do_not_interpolate_raw_exceptions():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(
        encoding="utf-8"
    )
    unsafe = []
    for number, line in enumerate(source.splitlines(), start=1):
        if "print(" not in line and "log_json(" not in line:
            continue
        if re.search(r"\{e\}|\{exc\}|error=str\((?:e|exc)\)", line):
            unsafe.append((number, line.strip()))

    assert not unsafe, f"Raw exception details remain in operational logs: {unsafe}"

def test_main_discord_error_responses_do_not_expose_raw_exceptions():
    source = (Path(__file__).resolve().parents[1] / "main.py").read_text(
        encoding="utf-8"
    )
    unsafe = []
    for number, line in enumerate(source.splitlines(), start=1):
        if not re.search(r"\\{(?:e|exc)\\}", line):
            continue
        if any(token in line for token in (
            ".send_message(", ".followup.send(", "discord.Embed("
        )):
            unsafe.append((number, line.strip()))

    assert not unsafe, f"Raw exception details remain in Discord responses: {unsafe}"
