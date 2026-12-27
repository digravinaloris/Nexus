"""Environment and host gate for disposable Cloudflare Worker spike routes."""


_LOCAL_ONLY_PREFIXES = ("/__spike/",)
_LOCAL_ONLY_PATHS = frozenset({"/__spike", "/internal/v1/dispatch"})


def is_local_test_path(path):
    """Return whether a path belongs to the disposable test-only surface."""
    return path in _LOCAL_ONLY_PATHS or any(
        path.startswith(prefix) for prefix in _LOCAL_ONLY_PREFIXES
    )


def _valid_loopback_port(port):
    """Validate a numeric port without converting unbounded attacker input."""
    if not port or len(port) > 5 or not port.isascii() or not port.isdecimal():
        return False
    return 1 <= int(port) <= 65535


def is_loopback_test_host(host):
    """Accept only loopback authorities for test-only Worker routes."""
    if not isinstance(host, str) or not host or any(ch.isspace() for ch in host):
        return False
    authority = host.lower()
    if "@" in authority or "/" in authority or "\\" in authority:
        return False
    for name in ("localhost", "127.0.0.1"):
        if authority == name:
            return True
        if authority.startswith(name + ":"):
            return _valid_loopback_port(authority[len(name) + 1:])
    if authority == "::1" or authority == "[::1]":
        return True
    if authority.startswith("[::1]:"):
        return _valid_loopback_port(authority[len("[::1]:"):])
    return False


def require_loopback_test_host(host):
    """Raise when a local-only test transport is reached from a public host."""
    if not is_loopback_test_host(host):
        raise ValueError("Local OAuth test transport is restricted to loopback hosts.")


def local_test_route_allowed(path, env):
    """Keep local test flags separate from production hostname enforcement."""
    if not is_local_test_path(path):
        return True
    return getattr(env, "SPIKE_LOCAL_TEST_MODE", "") == "true"
