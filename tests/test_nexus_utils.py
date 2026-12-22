"""Tests for the standalone Nexus Utils transcript API."""

from datetime import datetime, timezone
from pathlib import Path

import yaml

from nexus_utils.app import MAX_TRANSCRIPT_BYTES, create_app


class MemoryCollection:
    def __init__(self):
        self.documents = {}

    def insert_one(self, document):
        self.documents[document["transcript_id"]] = dict(document)

    def find_one(self, query, projection=None):
        document = self.documents.get(query["transcript_id"])
        if document is None:
            return None
        result = dict(document)
        if projection and projection.get("_id") is False:
            result.pop("_id", None)
        return result


def _client(collection=None, **config):
    values = {"TESTING": True, "NEXUS_UTILS_API_KEY": "k" * 40}
    values.update(config)
    return create_app(config=values, collection=collection).test_client()


def _headers(key="k" * 40):
    return {"Authorization": f"Bearer {key}"}


def _payload(**overrides):
    value = {
        "guild_id": "123456789012345678",
        "channel_id": "223456789012345678",
        "ticket_name": "ticket-support",
        "html": "<!DOCTYPE html><html><body>Transcript</body></html>",
    }
    value.update(overrides)
    return value


def test_health_is_public_and_does_not_require_database():
    client = _client()
    response = client.get("/")
    assert response.status_code == 200
    assert response.get_json() == {"service": "nexus-utils", "status": "ok"}
    assert client.get("/healthz").status_code == 200


def test_transcript_upload_requires_authentication():
    client = _client(MemoryCollection())
    response = client.post("/api/v1/transcripts", json=_payload())
    assert response.status_code == 401


def test_transcript_upload_and_retrieval_round_trip():
    collection = MemoryCollection()
    client = _client(collection)
    created = client.post("/api/v1/transcripts", json=_payload(), headers=_headers())
    assert created.status_code == 201
    transcript_id = created.get_json()["transcript_id"]
    assert len(transcript_id) == 32

    fetched = client.get(f"/api/v1/transcripts/{transcript_id}", headers=_headers())
    assert fetched.status_code == 200
    body = fetched.get_json()
    assert body["guild_id"] == "123456789012345678"
    assert body["channel_id"] == "223456789012345678"
    assert body["ticket_name"] == "ticket-support"
    assert body["html"] == _payload()["html"]
    assert datetime.fromisoformat(body["created_at"]).tzinfo == timezone.utc


def test_maximum_utf8_transcript_survives_json_escaping():
    client = _client(MemoryCollection())
    prefix = "<!DOCTYPE html>"
    emoji_count = (MAX_TRANSCRIPT_BYTES - len(prefix.encode("utf-8"))) // 4
    html = prefix + "😀" * emoji_count
    assert len(html.encode("utf-8")) <= MAX_TRANSCRIPT_BYTES

    response = client.post(
        "/api/v1/transcripts",
        json=_payload(html=html),
        headers=_headers(),
    )
    assert response.status_code == 201


def test_transcript_api_responses_are_never_cached():
    collection = MemoryCollection()
    client = _client(collection)
    created = client.post("/api/v1/transcripts", json=_payload(), headers=_headers())
    assert created.status_code == 201
    assert created.headers["Cache-Control"] == "no-store"
    assert created.headers["Pragma"] == "no-cache"

    transcript_id = created.get_json()["transcript_id"]
    fetched = client.get(f"/api/v1/transcripts/{transcript_id}", headers=_headers())
    assert fetched.status_code == 200
    assert fetched.headers["Cache-Control"] == "no-store"
    assert fetched.headers["Pragma"] == "no-cache"

    unauthorized = client.get(f"/api/v1/transcripts/{transcript_id}")
    assert unauthorized.status_code == 401
    assert unauthorized.headers["Cache-Control"] == "no-store"


def test_transcript_retrieval_requires_authentication():
    collection = MemoryCollection()
    client = _client(collection)
    created = client.post("/api/v1/transcripts", json=_payload(), headers=_headers())
    transcript_id = created.get_json()["transcript_id"]
    response = client.get(f"/api/v1/transcripts/{transcript_id}")
    assert response.status_code == 401


def test_transcript_payload_is_validated():
    client = _client(MemoryCollection())
    invalid_payloads = [
        _payload(guild_id="not-a-discord-id"),
        _payload(channel_id=223),
        _payload(ticket_name=" " * 101),
        _payload(html="<html>not a complete document</html>"),
        _payload(html="<!DOCTYPE html>" + "x" * 1_000_000),
        _payload(html="<!DOCTYPE html>" + chr(0xD800)),
    ]
    for payload in invalid_payloads:
        response = client.post("/api/v1/transcripts", json=payload, headers=_headers())
        assert response.status_code == 400


def test_missing_storage_configuration_fails_closed():
    client = _client()
    response = client.post("/api/v1/transcripts", json=_payload(), headers=_headers())
    assert response.status_code == 503


def test_short_or_missing_api_key_fails_closed():
    collection = MemoryCollection()
    client = _client(collection, NEXUS_UTILS_API_KEY="short")
    response = client.post("/api/v1/transcripts", json=_payload(), headers={"Authorization": "Bearer short"})
    assert response.status_code == 401


def test_readiness_is_separate_from_liveness_and_checks_storage():
    client = _client(MemoryCollection())
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.get_json() == {"service": "nexus-utils", "status": "ready"}

def test_readiness_reports_missing_storage_without_breaking_liveness():
    client = _client()
    assert client.get("/healthz").status_code == 200
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.get_json()["status"] == "not_ready"

def test_readiness_reports_database_ping_failure():
    class BrokenDatabase:
        def command(self, name):
            raise RuntimeError("database unavailable")
    class MongoLikeCollection(MemoryCollection):
        database = BrokenDatabase()
    response = _client(MongoLikeCollection()).get("/readyz")
    assert response.status_code == 503
    assert response.get_json()["status"] == "not_ready"


def test_readiness_does_not_log_database_exception_details(caplog):
    class BrokenDatabase:
        def command(self, name):
            raise RuntimeError("sensitive database connection detail")

    class MongoLikeCollection(MemoryCollection):
        database = BrokenDatabase()

    response = _client(MongoLikeCollection()).get("/readyz")
    assert response.status_code == 503
    assert "Nexus Utils readiness check failed" in caplog.text
    assert "sensitive database connection detail" not in caplog.text


def test_readiness_fails_when_api_key_is_missing_or_invalid():
    collection = MemoryCollection()
    for key in ("", "short", "x" * 513, "space " + "x" * 40):
        response = _client(collection, NEXUS_UTILS_API_KEY=key).get("/readyz")
        assert response.status_code == 503
        assert response.get_json()["status"] == "not_ready"


def test_transcript_storage_failure_does_not_log_exception_details(caplog):
    class BrokenCollection:
        def insert_one(self, document):
            raise RuntimeError("sensitive MongoDB URI and credentials")

    response = _client(BrokenCollection()).post(
        "/api/v1/transcripts", json=_payload(), headers=_headers()
    )
    assert response.status_code == 503
    assert "Nexus Utils transcript persistence failed" in caplog.text
    assert "sensitive MongoDB URI and credentials" not in caplog.text


def test_transcript_retrieval_failure_does_not_log_exception_details(caplog):
    class BrokenCollection:
        def find_one(self, query, projection=None):
            raise RuntimeError("sensitive MongoDB URI and credentials")

    response = _client(BrokenCollection()).get(
        "/api/v1/transcripts/" + "A" * 32, headers=_headers()
    )
    assert response.status_code == 503
    assert "Nexus Utils transcript retrieval failed" in caplog.text
    assert "sensitive MongoDB URI and credentials" not in caplog.text


def test_render_blueprint_is_manual_free_and_uses_bounded_waitress():
    blueprint = yaml.safe_load((Path(__file__).resolve().parents[1] / "render.yaml").read_text(encoding="utf-8"))
    service = next(item for item in blueprint["services"] if item["name"] == "nexus-utils")
    assert service["type"] == "web"
    assert service["plan"] == "free"
    assert service["autoDeploy"] is False
    assert service["healthCheckPath"] == "/healthz"
    assert "--threads=4" in service["startCommand"]
    assert "--connection-limit=32" in service["startCommand"]
    assert "--channel-timeout=10" in service["startCommand"]
    env = {item["key"]: item for item in service["envVars"]}
    assert env["NEXUS_UTILS_API_KEY"]["generateValue"] is True
    assert env["NEXUS_UTILS_MONGODB_URI"]["sync"] is False

class FailingCollection:
    def __init__(self, error):
        self.error = error

    def insert_one(self, document):
        raise self.error

    def find_one(self, query, projection=None):
        raise self.error


def test_transcript_storage_failure_logs_only_exception_type(caplog):
    sensitive_details = "mongodb://private-user:private-password@db.internal"
    client = _client(FailingCollection(RuntimeError(sensitive_details)))

    response = client.post(
        "/api/v1/transcripts", json=_payload(), headers=_headers()
    )

    assert response.status_code == 503
    assert "Nexus Utils transcript persistence failed (RuntimeError)" in caplog.text
    assert sensitive_details not in caplog.text


def test_transcript_retrieval_failure_logs_only_exception_type(caplog):
    sensitive_details = "mongodb://private-user:private-password@db.internal"
    client = _client(FailingCollection(RuntimeError(sensitive_details)))

    response = client.get(
        "/api/v1/transcripts/" + "a" * 32, headers=_headers()
    )

    assert response.status_code == 503
    assert "Nexus Utils transcript retrieval failed (RuntimeError)" in caplog.text
    assert sensitive_details not in caplog.text
