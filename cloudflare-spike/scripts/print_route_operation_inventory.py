"""Print the current route-to-Worker operation inventory as JSON.

Run from the repository root:
    python cloudflare-spike/scripts/print_route_operation_inventory.py

This is a read-only audit helper. It does not call Cloudflare or inspect secrets.
"""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST_MODULE = ROOT / "cloudflare-spike" / "tests" / "test_route_operation_contract.py"


def load_contract_module():
    spec = importlib.util.spec_from_file_location(
        "nexus_route_operation_contract", TEST_MODULE
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to load the route-operation contract scanner")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_inventory():
    contract = load_contract_module()
    endpoint_operations = contract._route_operation_map()
    route_used = set().union(*endpoint_operations.values()) if endpoint_operations else set()
    worker_covered = route_used & contract.WORKER_SUPPORTED_OPERATIONS
    deferred = route_used - contract.WORKER_SUPPORTED_OPERATIONS

    return {
        "schema_version": 1,
        "source_modules": list(contract.ROUTE_MODULES),
        "summary": {
            "endpoint_count": len(endpoint_operations),
            "route_operation_count": len(route_used),
            "worker_covered_route_operation_count": len(worker_covered),
            "deferred_route_operation_count": len(deferred),
        },
        "endpoints": {
            endpoint: {
                "operations": sorted(operations),
                "worker_covered": sorted(operations & contract.WORKER_SUPPORTED_OPERATIONS),
                "deferred": sorted(operations - contract.WORKER_SUPPORTED_OPERATIONS),
            }
            for endpoint, operations in sorted(endpoint_operations.items())
        },
    }


if __name__ == "__main__":
    print(json.dumps(build_inventory(), indent=2, sort_keys=True))
