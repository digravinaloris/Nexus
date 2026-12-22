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
