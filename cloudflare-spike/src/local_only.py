"""Environment gate for disposable Cloudflare Worker spike routes."""


_LOCAL_ONLY_PREFIXES = ("/__spike/",)
_LOCAL_ONLY_PATHS = frozenset({"/__spike", "/internal/v1/dispatch"})


def local_test_route_allowed(path, env):
    """Allow fixture endpoints only when the local test flag is explicitly set."""
    is_local_only = path in _LOCAL_ONLY_PATHS or any(
        path.startswith(prefix) for prefix in _LOCAL_ONLY_PREFIXES
    )
    if not is_local_only:
        return True
    return getattr(env, "SPIKE_LOCAL_TEST_MODE", "") == "true"
