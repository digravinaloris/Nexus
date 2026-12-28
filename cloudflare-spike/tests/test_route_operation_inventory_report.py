"""Tests for the read-only route operation inventory report."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "print_route_operation_inventory.py"
SPEC = importlib.util.spec_from_file_location("route_inventory_report", SCRIPT)
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)


class RouteOperationInventoryReportTests(unittest.TestCase):
    def test_inventory_partitions_operations_and_sorts_output(self):
        contract = SimpleNamespace(
            ROUTE_MODULES=("web/z.py", "web/a.py"),
            WORKER_SUPPORTED_OPERATIONS=frozenset({"covered_b", "covered_a"}),
            _route_operation_map=lambda: {
                "z_endpoint": {"deferred_z", "covered_b"},
                "a_endpoint": {"covered_a", "deferred_a"},
            },
        )
        with patch.object(REPORT, "load_contract_module", return_value=contract):
            inventory = REPORT.build_inventory()

        self.assertEqual(inventory["schema_version"], 1)
        self.assertEqual(inventory["source_modules"], ["web/z.py", "web/a.py"])
        self.assertEqual(
            inventory["summary"],
            {
                "endpoint_count": 2,
                "route_operation_count": 4,
                "worker_covered_route_operation_count": 2,
                "deferred_route_operation_count": 2,
            },
        )
        self.assertEqual(list(inventory["endpoints"]), ["a_endpoint", "z_endpoint"])
        self.assertEqual(
            inventory["endpoints"]["a_endpoint"],
            {
                "operations": ["covered_a", "deferred_a"],
                "worker_covered": ["covered_a"],
                "deferred": ["deferred_a"],
            },
        )
        self.assertEqual(
            inventory["endpoints"]["z_endpoint"],
            {
                "operations": ["covered_b", "deferred_z"],
                "worker_covered": ["covered_b"],
                "deferred": ["deferred_z"],
            },
        )

    def test_empty_route_inventory_has_zeroed_summary(self):
        contract = SimpleNamespace(
            ROUTE_MODULES=(),
            WORKER_SUPPORTED_OPERATIONS=frozenset(),
            _route_operation_map=lambda: {},
        )
        with patch.object(REPORT, "load_contract_module", return_value=contract):
            inventory = REPORT.build_inventory()

        self.assertEqual(inventory["endpoints"], {})
        self.assertEqual(
            inventory["summary"],
            {
                "endpoint_count": 0,
                "route_operation_count": 0,
                "worker_covered_route_operation_count": 0,
                "deferred_route_operation_count": 0,
            },
        )

    def test_worker_coverage_and_deferred_operations_are_disjoint(self):
        contract = SimpleNamespace(
            ROUTE_MODULES=(),
            WORKER_SUPPORTED_OPERATIONS=frozenset({"shared"}),
            _route_operation_map=lambda: {"endpoint": {"shared", "pending"}},
        )
        with patch.object(REPORT, "load_contract_module", return_value=contract):
            endpoint = REPORT.build_inventory()["endpoints"]["endpoint"]

        self.assertFalse(set(endpoint["worker_covered"]) & set(endpoint["deferred"]))
        self.assertEqual(
            set(endpoint["worker_covered"]) | set(endpoint["deferred"]),
            set(endpoint["operations"]),
        )


if __name__ == "__main__":
    unittest.main()
