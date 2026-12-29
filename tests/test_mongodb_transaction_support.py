"""Real MongoDB replica-set transaction smoke tests for CI.

These tests intentionally use an isolated ephemeral MongoDB service. They prove
that the CI topology and installed PyMongo driver support multi-document
transactions; they do not claim that the production MongoDB deployment has the
same topology or that application kill-switch operations are transactional.
"""

import os
import time
import uuid

import pytest
from pymongo import MongoClient
from pymongo.errors import OperationFailure
from pymongo.write_concern import WriteConcern


@pytest.fixture(scope="module")
def transaction_database():
    uri = os.environ.get("MONGODB_TEST_URI")
    if not uri:
        pytest.skip("MONGODB_TEST_URI is not configured")

    direct_uri = uri.split("?", 1)[0].rstrip("/") + "/?directConnection=true"
    bootstrap = MongoClient(direct_uri, serverSelectionTimeoutMS=2_000)
    try:
        bootstrap.admin.command("ping")
        try:
            bootstrap.admin.command("replSetGetStatus")
        except OperationFailure as exc:
            if exc.code != 94:  # NotYetInitialized
                raise
            bootstrap.admin.command({
                "replSetInitiate": {
                    "_id": "rs0",
                    "members": [{"_id": 0, "host": "localhost:27017"}],
                }
            })

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                hello = bootstrap.admin.command("hello")
                if hello.get("setName") == "rs0" and hello.get("isWritablePrimary"):
                    break
            except Exception:
                pass
            time.sleep(0.5)
        else:
            pytest.fail("MongoDB replica set did not elect a primary within 30 seconds")
    finally:
        bootstrap.close()

    client = MongoClient(uri, serverSelectionTimeoutMS=5_000)
    database = client[f"nexus_transaction_ci_{uuid.uuid4().hex}"]
    try:
        yield database
    finally:
        client.drop_database(database.name)
        client.close()


def test_replica_set_supports_transaction_commit_and_abort(transaction_database):
    hello = transaction_database.client.admin.command("hello")
    assert hello.get("setName") == "rs0"
    assert hello.get("isWritablePrimary") is True

    records = transaction_database.get_collection(
        "transaction_probe",
        write_concern=WriteConcern("majority"),
    )
    client = transaction_database.client

    with client.start_session() as session:
        with session.start_transaction():
            records.insert_one({"_id": "committed"}, session=session)

    assert records.find_one({"_id": "committed"}) is not None

    class AbortProbe(Exception):
        pass

    with client.start_session() as session:
        with pytest.raises(AbortProbe):
            with session.start_transaction():
                records.insert_one({"_id": "rolled-back"}, session=session)
                raise AbortProbe

    assert records.find_one({"_id": "rolled-back"}) is None
