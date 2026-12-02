"""Collect Flask routes without changing the historical endpoint names.

The dashboard templates still call url_for("dash_*"), so these routes are
registered directly on the app instead of being moved under Blueprint prefixes.
"""
from __future__ import annotations


class Routes:
    def __init__(self):
        self._rules = []

    def route(self, rule, **options):
        def decorator(view):
            self._rules.append((rule, view, dict(options)))
            return view

        return decorator

    def register(self, app):
        """Register routes and fail early on ambiguous endpoint or method clashes."""
        for rule, view, options in self._rules:
            route_options = dict(options)
            endpoint = route_options.pop("endpoint", view.__name__)

            existing_view = app.view_functions.get(endpoint)
            if existing_view is not None and existing_view is not view:
                raise ValueError(
                    f"Duplicate Flask endpoint {endpoint!r}: "
                    f"{existing_view.__module__}.{existing_view.__name__} and "
                    f"{view.__module__}.{view.__name__}"
                )

            methods = set(route_options.get("methods") or ("GET",))
            if "GET" in methods:
                methods.add("HEAD")
            methods.discard("OPTIONS")

            for registered in app.url_map.iter_rules():
                if registered.rule != rule:
                    continue
                registered_methods = set(registered.methods or ())
                registered_methods.discard("OPTIONS")
                conflicts = methods & registered_methods
                if conflicts:
                    conflict_list = ", ".join(sorted(conflicts))
                    raise ValueError(
                        f"Route {rule!r} conflicts on {conflict_list} "
                        f"with endpoint {registered.endpoint!r}"
                    )

            app.add_url_rule(
                rule,
                endpoint=endpoint,
                view_func=view,
                **route_options,
            )
