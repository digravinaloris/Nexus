"""Fail-closed route boundary for the isolated Cloudflare Flask Worker.

Every exposed route has an explicit security contract: HTTP methods, auth
classification, direct BotService operations, and response-data classification.
These contracts are a prerequisite for enabling routes, not proof of full
behavioral or transitive-helper parity.
"""

from flask import jsonify, request
from werkzeug.exceptions import MethodNotAllowed, ServiceUnavailable

from local_only import is_loopback_test_host


_PUBLIC_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

WORKER_ROUTE_CONTRACTS = {
    "home": {
        "enabled_by_default": True,
        "methods": _PUBLIC_METHODS,
        "auth": "public",
        "operations": frozenset({"health_snapshot"}),
        "data_classification": "public-health",
    },
    "favicon": {
        "enabled_by_default": True,
        "methods": _PUBLIC_METHODS,
        "auth": "public",
        "operations": frozenset(),
        "data_classification": "public-static-asset",
    },
    "static_nexus_css": {
        "enabled_by_default": True,
        "methods": _PUBLIC_METHODS,
        "auth": "public",
        "operations": frozenset(),
        "data_classification": "public-static-asset",
    },
    "public_status_page": {
        "enabled_by_default": False,
        "optional_public": True,
        "methods": _PUBLIC_METHODS,
        "auth": "public",
        "operations": frozenset({"public_status_snapshot"}),
        "data_classification": "public-operational-status",
    },
    "github_release_webhook": {
        "enabled_by_default": False,
        "optional_webhook": True,
        "methods": frozenset({"POST"}),
        "auth": "github-hmac",
        "operations": frozenset({"api_handle_github_release"}),
        "data_classification": "verified-github-release-event",
    },
    "verify_page": {
        "enabled_by_default": False,
        "methods": frozenset({"GET"}),
        "auth": "bearer-token",
        "operations": frozenset({"verify_challenge_form_snapshot"}),
        "data_classification": "token-bound-verification-form",
    },
    "verify_submit": {
        "enabled_by_default": False,
        "methods": frozenset({"POST"}),
        "auth": "bearer-token-and-turnstile",
        "operations": frozenset({
            "verify_challenge_form_snapshot",
            "verify_record_failed_attempt",
            "verify_complete",
        }),
        "data_classification": "token-bound-verification-mutation",
    },
}

# The route gate does not implement bearer-token authentication. Therefore,
# only explicitly public contracts may enter either public allowlist. This is
# deliberately fail-closed: adding an auth-protected route to either set must
# never make it reachable merely by toggling a configuration flag.
WORKER_ENABLED_FLASK_ENDPOINTS = frozenset(
    endpoint
    for endpoint, contract in WORKER_ROUTE_CONTRACTS.items()
    if contract["enabled_by_default"] and contract["auth"] == "public"
)

WORKER_OPTIONAL_PUBLIC_ENDPOINTS = frozenset(
    endpoint
    for endpoint, contract in WORKER_ROUTE_CONTRACTS.items()
    if contract.get("optional_public", False) and contract["auth"] == "public"
)

WORKER_GITHUB_WEBHOOK_ENDPOINTS = frozenset(
    endpoint
    for endpoint, contract in WORKER_ROUTE_CONTRACTS.items()
    if contract.get("optional_webhook", False) and contract["auth"] == "github-hmac"
)

WORKER_LOCAL_TEST_ENDPOINTS = frozenset({
    "runtime_import_boundary_probe",
    "write_wsgi_session_probe",
    "write_wsgi_oauth_state_probe",
    "consume_wsgi_oauth_state_probe",
    "read_wsgi_session_probe",
    "downgrade_wsgi_session_key_probe",
    "read_wsgi_session_key_version_probe",
    "rotate_wsgi_session_probe",
    "revoke_wsgi_session_probe",
    "expire_wsgi_idle_session_probe",
    "expire_wsgi_absolute_session_probe",
    "oauth_session_probe",
    "oauth_admin_guilds_probe",
    "dash_login",
    "dash_login_discord",
    "dash_callback",
    "dash_logout",
})


def require_worker_route(
    endpoint: str | None,
    *,
    local_test_mode: bool = False,
    public_status_enabled: bool = False,
    github_release_webhook_enabled: bool = False,
) -> None:
    """Reject every Flask endpoint not explicitly approved for this runtime."""
    # Let Flask's own not-found handler process unmatched paths; there is no
    # endpoint code to expose when request.endpoint is None.
    if endpoint is None:
        return
    allowed = WORKER_ENABLED_FLASK_ENDPOINTS
    if public_status_enabled:
        allowed = allowed | WORKER_OPTIONAL_PUBLIC_ENDPOINTS
    if github_release_webhook_enabled:
        allowed = allowed | WORKER_GITHUB_WEBHOOK_ENDPOINTS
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
    github_release_webhook_enabled: bool = False,
) -> None:
    """Install a default-deny gate before any real Flask route executes."""

    @app.before_request
    def enforce_worker_route_capability():
        # Flask leaves request.endpoint unset when URL matching fails because
        # the path exists but the HTTP method is not allowed. Re-raise that
        # routing error before asset hooks can return a response.
        routing_error = request.routing_exception
        if isinstance(routing_error, MethodNotAllowed):
            raise routing_error
        try:
            require_worker_route(
                request.endpoint,
                local_test_mode=(
                    local_test_mode
                    and is_loopback_test_host(request.environ.get("SERVER_NAME"))
                ),
                public_status_enabled=public_status_enabled,
                github_release_webhook_enabled=github_release_webhook_enabled,
            )
            contract = WORKER_ROUTE_CONTRACTS.get(request.endpoint)
            if contract and request.method not in contract["methods"]:
                raise MethodNotAllowed(valid_methods=sorted(contract["methods"]))
        except ServiceUnavailable:
            return jsonify({"error": "route_not_available"}), 503
        return None
