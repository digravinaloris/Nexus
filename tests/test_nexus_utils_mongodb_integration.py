"""End-to-end transcript persistence test against a real MongoDB instance.

Run with NEXUS_UTILS_MONGODB_URI set. The CI workflow supplies an ephemeral
MongoDB service; no production database is contacted.
"""

import os
from uuid import uuid4

from pymongo import MongoClient

from nexus_utils.app import create_app


def test_transcript_round_trip_and_readiness_with_real_mongodb():
    uri = os.environ.get("NEXUS_UTILS_MONGODB_URI")
    if not uri:
        raise AssertionError("NEXUS_UTILS_MONGODB_URI must be configured for this test")

    client = MongoClient(uri, serverSelectionTimeoutMS=5_000)
    database = client["nexus_utils_ci"]
    collection = database[f"transcripts_{uuid4().hex}"]
    api_key = "ci-only-test-key-" + "x" * 40
    app = create_app(
        config={
            "TESTING": True,
            "NEXUS_UTILS_API_KEY": api_key,
            "NEXUS_UTILS_MONGODB_URI": uri,
        },
        collection=collection,
    )

    try:
        client.admin.command("ping")
        http = app.test_client()

        ready = http.get("/readyz")
        assert ready.status_code == 200
        assert ready.get_json() == {"service": "nexus-utils", "status": "ready"}

        payload = {
            "guild_id": "123456789012345678",
            "channel_id": "223456789012345678",
            "ticket_name": "integration-ticket",
            "html": "<!DOCTYPE html><html><body>MongoDB integration</body></html>",
        }
        created = http.post(
            "/api/v1/transcripts",
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
        )
        assert created.status_code == 201
        transcript_id = created.get_json()["transcript_id"]

        # Verify the record is persisted in MongoDB, not only returned by Flask.
        stored = collection.find_one({"transcript_id": transcript_id})
        assert stored is not None
        assert stored["html"] == payload["html"]

        fetched = http.get(
            f"/api/v1/transcripts/{transcript_id}",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        assert fetched.status_code == 200
        assert fetched.get_json()["html"] == payload["html"]
        assert fetched.headers["Cache-Control"] == "no-store"
    finally:
        collection.drop()
        client.close()
