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

from jinja2 import Environment, FileSystemLoader, StrictUndefined, meta


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIR = ROOT / "templates"


class TemplateCompilationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.environment = Environment(
            loader=FileSystemLoader(str(TEMPLATE_DIR)),
            undefined=StrictUndefined,
            autoescape=True,
        )

    def _template_names(self):
        self.assertTrue(TEMPLATE_DIR.is_dir(), "Repository templates directory is missing")
        names = sorted(
            path.relative_to(TEMPLATE_DIR).as_posix()
            for path in TEMPLATE_DIR.rglob("*.html")
            if path.is_file()
        )
        self.assertTrue(names, "No HTML templates were found")
        return names

    def test_every_html_template_compiles(self):
        failures = []
        for name in self._template_names():
            with self.subTest(template=name):
                try:
                    self.environment.get_template(name)
                except Exception as exc:
                    failures.append(f"{name}: {type(exc).__name__}: {exc}")

        self.assertFalse(
            failures,
            "One or more shipped Jinja templates failed compilation:\\n"
            + "\\n".join(failures),
        )

    def test_static_template_dependencies_resolve(self):
        """Resolve literal extends/include/import references, not just syntax."""
        failures = []
        for name in self._template_names():
            with self.subTest(template=name):
                try:
                    source, _, _ = self.environment.loader.get_source(self.environment, name)
                    references = meta.find_referenced_templates(
                        self.environment.parse(source)
                    )
                    for reference in references:
                        # None means a dynamic expression such as {% include page %};
                        # its target can only be known when the application renders.
                        if reference is None:
                            continue
                        try:
                            self.environment.get_template(reference)
                        except Exception as exc:
                            failures.append(
                                f"{name} -> {reference}: {type(exc).__name__}: {exc}"
                            )
                except Exception as exc:
                    failures.append(f"{name}: {type(exc).__name__}: {exc}")

        self.assertFalse(
            failures,
            "One or more static Jinja template dependencies could not be resolved:\\n"
            + "\\n".join(failures),
        )


if __name__ == "__main__":
    unittest.main()
