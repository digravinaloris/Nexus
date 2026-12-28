"""Regression tests for staging HTTPS authority validation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_staging_readiness import _https_url


class StagingHttpsAuthorityValidationTests(unittest.TestCase):
    def test_valid_https_url_with_explicit_port_is_accepted(self):
        self.assertTrue(_https_url("https://bot-staging.example.test:8443/api"))

    def test_non_numeric_port_is_rejected(self):
        self.assertFalse(_https_url("https://bot-staging.example.test:invalid"))

    def test_out_of_range_port_is_rejected(self):
        self.assertFalse(_https_url("https://bot-staging.example.test:65536"))

    def test_zero_port_is_rejected(self):
        self.assertFalse(_https_url("https://bot-staging.example.test:0"))

    def test_whitespace_in_url_is_rejected(self):
        self.assertFalse(_https_url("https://bot-staging.example.test /callback"))


if __name__ == "__main__":
    unittest.main()
