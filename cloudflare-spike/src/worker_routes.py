"""Fail-closed route boundary for the isolated Cloudflare Flask Worker.

Only the existing JSON health endpoint and the explicitly served favicon are
currently exposed by the WSGI Worker. All OAuth, dashboard, REST, webhook,
verification, appeal, and administrative routes remain disabled until their
complete authentication, authorization, DTO, and behavior contracts pass.
"""

from flask import jsonify, request
from werkzeug.exceptions import ServiceUnavailable


WORKER_ENABLED_FLASK_ENDPOINTS = frozenset({
    "home",
    "favicon",
})


def require_worker_route(endpoint: str | None) -> None:
    """Reject every Flask endpoint not explicitly approved for Worker exposure."""
    if endpoint not in WORKER_ENABLED_FLASK_ENDPOINTS:
        raise ServiceUnavailable(
            description="This route is not enabled on the Cloudflare Worker."
        )


def install_worker_route_gate(app) -> None:
    """Install a default-deny gate before any real Flask route executes."""

    @app.before_request
    def enforce_worker_route_capability():
        try:
            require_worker_route(request.endpoint)
        except ServiceUnavailable:
            return jsonify({"error": "route_not_available"}), 503
        return None
