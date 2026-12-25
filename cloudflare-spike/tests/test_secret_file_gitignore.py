"""Regression tests for local Cloudflare/Wrangler secret-file exclusions."""

from pathlib import Path
import unittest


class WranglerSecretGitignoreTests(unittest.TestCase):
    def test_local_secret_and_generated_state_patterns_are_ignored(self):
        repository_root = Path(__file__).resolve().parents[2]
        patterns = set((repository_root / ".gitignore").read_text(encoding="utf-8").splitlines())

        self.assertIn(".dev.vars", patterns)
        self.assertIn(".dev.vars.*", patterns)
        self.assertIn(".wrangler/", patterns)


if __name__ == "__main__":
    unittest.main()
