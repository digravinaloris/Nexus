"""Packaging checks for the Cloudflare Worker runtime dependency set."""

import tomllib
import unittest
from pathlib import Path


PROJECT_FILE = Path(__file__).resolve().parents[1] / "pyproject.toml"


class WorkerRuntimeDependencyTests(unittest.TestCase):
    def test_flask_import_closure_dependencies_are_runtime_dependencies(self):
        with PROJECT_FILE.open("rb") as stream:
            project = tomllib.load(stream)

        runtime_dependencies = {
            item.split(";", 1)[0].split("[", 1)[0].split("=", 1)[0].strip().lower()
            for item in project["project"]["dependencies"]
        }

        # These are imported while the staged Flask application is constructed:
        # localization.i18n imports yaml and web.public imports pyotp.
        self.assertIn("pyyaml", runtime_dependencies)
        self.assertIn("pyotp", runtime_dependencies)

    def test_worker_sdk_remains_a_development_only_dependency(self):
        with PROJECT_FILE.open("rb") as stream:
            project = tomllib.load(stream)

        runtime_dependencies = {
            item.split(";", 1)[0].split("[", 1)[0].split("=", 1)[0].strip().lower()
            for item in project["project"]["dependencies"]
        }
        dev_dependencies = {
            item.split(";", 1)[0].split("[", 1)[0].split("=", 1)[0].strip().lower()
            for item in project["dependency-groups"]["dev"]
        }

        self.assertIn("workers-py", dev_dependencies)
        self.assertIn("workers-runtime-sdk", dev_dependencies)
        self.assertNotIn("workers-py", runtime_dependencies)
        self.assertNotIn("workers-runtime-sdk", runtime_dependencies)


if __name__ == "__main__":
    unittest.main()
