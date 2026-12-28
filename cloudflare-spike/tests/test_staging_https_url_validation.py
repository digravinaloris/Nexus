"""Regression tests for malformed HTTPS URLs in the staging preflight."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_staging_readiness import _https_url


class StagingHttpsUrlTests(unittest.TestCase):
    def test_malformed_ipv6_authority_is_rejected_without_raising(self):
        self.assertFalse(_https_url("https://["))

    def test_incomplete_ipv6_authority_is_rejected_without_raising(self):
        self.assertFalse(_https_url("https://[::1"))

    def test_valid_https_url_is_accepted(self):
        self.assertTrue(_https_url("https://staging.example.test/callback"))


if __name__ == "__main__":
    unittest.main()
