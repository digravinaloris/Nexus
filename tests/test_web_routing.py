import pytest
from flask import Flask

from web.routing import Routes


def test_routes_keep_function_endpoint_names():
    app = Flask(__name__)
    routes = Routes()

    @routes.route("/dashboard")
    def dash_home():
        return "dashboard"

    routes.register(app)

    assert app.view_functions["dash_home"] is dash_home
    assert app.test_client().get("/dashboard").data == b"dashboard"


def test_routes_allow_distinct_methods_on_the_same_path():
    app = Flask(__name__)
    routes = Routes()

    @routes.route("/resource", methods=["GET"])
    def read_resource():
        return "read"

    @routes.route("/resource", methods=["POST"])
    def write_resource():
        return "write"

    routes.register(app)
    client = app.test_client()

    assert client.get("/resource").data == b"read"
    assert client.post("/resource").data == b"write"


def test_routes_reject_duplicate_endpoint_names():
    app = Flask(__name__)
    first = Routes()
    second = Routes()

    @first.route("/first")
    def shared_endpoint():
        return "first"

    @second.route("/second")
    def shared_endpoint():
        return "second"

    first.register(app)
    with pytest.raises(ValueError, match="Duplicate Flask endpoint"):
        second.register(app)


def test_routes_reject_overlapping_methods_for_the_same_path():
    app = Flask(__name__)
    routes = Routes()

    @routes.route("/duplicate", methods=["GET"])
    def first_handler():
        return "first"

    @routes.route("/duplicate", methods=["GET"])
    def second_handler():
        return "second"

    with pytest.raises(ValueError, match="conflicts on GET"):
        routes.register(app)
