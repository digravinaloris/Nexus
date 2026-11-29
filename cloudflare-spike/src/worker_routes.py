"""Fail-closed route boundary for the isolated Cloudflare Flask Worker.

Only the existing JSON health endpoint and favicon are exposed by default.
The public status page is separately opt-in and read-only. OAuth, dashboard,
REST, webhook, verification, appeal, and administrative routes remain disabled
until their complete security and behavior contracts pass. Test-only session
probes are enabled only by the explicit local spike test flag.
"""

from flask import jsonify, request
from werkzeug.exceptions import ServiceUnavailable


WORKER_ENABLED_FLASK_ENDPOINTS = frozenset({
    "home",
    "favicon",
})

WORKER_OPTIONAL_PUBLIC_ENDPOINTS = frozenset({
    "public_status_page",
})

WORKER_LOCAL_TEST_ENDPOINTS = frozenset({
    "runtime_import_boundary_probe",
    "write_wsgi_session_probe",
    "write_wsgi_oauth_state_probe",
    "consume_wsgi_oauth_state_probe",
    "read_wsgi_session_probe",
    "rotate_wsgi_session_probe",
    "revoke_wsgi_session_probe",
    "expire_wsgi_idle_session_probe",
    "expire_wsgi_absolute_session_probe",
})


def require_worker_route(
    endpoint: str | None,
    *,
    local_test_mode: bool = False,
    public_status_enabled: bool = False,
) -> None:
    """Reject every Flask endpoint not explicitly approved for this runtime."""
    # Let Flask's own not-found handler process unmatched paths; there is no
    # endpoint code to expose when request.endpoint is None.
    if endpoint is None:
        return
    allowed = WORKER_ENABLED_FLASK_ENDPOINTS
    if public_status_enabled:
        allowed = allowed | WORKER_OPTIONAL_PUBLIC_ENDPOINTS
    if local_test_mode:
        allowed = allowed | WORKER_LOCAL_TEST_ENDPOINTS
    if endpoint not in allowed:
        raise ServiceUnavailable(
            description="This route is not enabled on the Cloudflare Worker."
        )


def install_worker_route_gate(
    app,
    *,
    local_test_mode: bool = False,
    public_status_enabled: bool = False,
) -> None:
    """Install a default-deny gate before any real Flask route executes."""

    @app.before_request
    def enforce_worker_route_capability():
        # Let Flask generate its normal 404 for paths that do not resolve to
        # any registered endpoint. Only registered-but-disabled routes get 503.
        if request.endpoint is None:
            return None
        try:
            require_worker_route(
                request.endpoint,
                local_test_mode=local_test_mode,
                public_status_enabled=public_status_enabled,
            )
        except ServiceUnavailable:
            return jsonify({"error": "route_not_available"}), 503
        return None
