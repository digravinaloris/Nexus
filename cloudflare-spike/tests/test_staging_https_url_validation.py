"""Boundary tests for HTTPS endpoints in the Cloudflare staging preflight."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_staging_readiness import _https_url


class StagingHttpsUrlValidationTests(unittest.TestCase):
    def test_accepts_valid_https_endpoints(self):
        for value in (
            "https://staging.example.test",
            "https://staging.example.test/callback",
            "https://staging.example.test:443/callback?source=discord",
            "https://127.0.0.1:8443/bot-service",
        ):
            with self.subTest(value=value):
                self.assertTrue(_https_url(value))

    def test_rejects_non_https_and_missing_hosts(self):
        for value in (
            "http://staging.example.test",
            "ftp://staging.example.test",
            "https:",
            "https:///callback",
            "",
        ):
            with self.subTest(value=value):
                self.assertFalse(_https_url(value))

    def test_rejects_credentials_and_whitespace(self):
        for value in (
            "https://user:password@staging.example.test",
            "https://staging.example.test/path with spaces",
            " https://staging.example.test",
            "https://staging.example.test\n/callback",
        ):
            with self.subTest(value=value):
                self.assertFalse(_https_url(value))

    def test_rejects_empty_userinfo_delimiter(self):
        # An empty username makes parsed.username falsey, but still introduces
        # user-info syntax in the authority and should never be accepted.
        self.assertFalse(_https_url("https://@staging.example.test/callback"))

    def test_rejects_malformed_authorities_and_ports(self):
        for value in (
            "https://[::1",
            "https://staging.example.test:not-a-port",
            "https://staging.example.test:0",
            "https://staging.example.test:65536",
        ):
            with self.subTest(value=value):
                self.assertFalse(_https_url(value))


if __name__ == "__main__":
    unittest.main()
