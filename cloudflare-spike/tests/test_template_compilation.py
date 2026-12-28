"""Compile every shipped Jinja template as part of the Cloudflare staging test suite.

The staged Worker uses the same Flask templates as the repository. A smoke test
of only /status can miss syntax errors in dashboard, login, appeal, and
verification templates that are not reachable while the Worker route gate is
closed. Compilation is deliberately side-effect-free: it does not render
requests or enable routes.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = ROOT / "templates"


class TemplateCompilationTests(unittest.TestCase):
    def test_every_html_template_compiles(self):
        self.assertTrue(TEMPLATE_DIR.is_dir(), "Repository templates directory is missing")
        template_names = sorted(
            path.relative_to(TEMPLATE_DIR).as_posix()
            for path in TEMPLATE_DIR.rglob("*.html")
            if path.is_file()
        )
        self.assertTrue(template_names, "No HTML templates were found")

        environment = Environment(
            loader=FileSystemLoader(str(TEMPLATE_DIR)),
            undefined=StrictUndefined,
            autoescape=True,
        )
        failures = []
        for name in template_names:
            with self.subTest(template=name):
                try:
                    environment.get_template(name)
                except Exception as exc:
                    failures.append(f"{name}: {type(exc).__name__}: {exc}")

        self.assertFalse(
            failures,
            "One or more shipped Jinja templates failed compilation:\\n"
            + "\\n".join(failures),
        )


if __name__ == "__main__":
    unittest.main()
