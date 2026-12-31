from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace

from scripts import check_mongodb_transactions as preflight


class FakeCollection:
    def __init__(self):
        self.documents = {}

    def insert_one(self, document, session=None):
        self.documents[document["_id"]] = dict(document)

    def find_one(self, query):
        return self.documents.get(query["_id"])


class FakeDatabase:
    def __init__(self):
        self.collections = {}

    def get_collection(self, name, write_concern=None):
        return self.collections.setdefault(name, FakeCollection())


class FakeSession:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def with_transaction(self, callback, write_concern=None):
        return callback(self)

    @contextmanager
    def start_transaction(self, write_concern=None):
        snapshot = {
            name: deepcopy(collection.documents)
            for name, collection in self.database.collections.items()
        }
        try:
            yield self
        except Exception:
            for name, collection in self.database.collections.items():
                collection.documents = snapshot.get(name, {})
            raise


class FakeClient:
    def __init__(self, uri, **kwargs):
        self.uri = uri
        self.database = FakeDatabase()
        self.dropped = []
        self.closed = False
        self.admin = SimpleNamespace(command=self.command)

    def __getitem__(self, name):
        self.database.name = name
        return self.database

    def command(self, name):
        if name == "hello":
            return {"setName": "rs0"}
        if name == "buildInfo":
            return {"version": "8.0.test"}
        raise AssertionError(name)

    def start_session(self):
        return FakeSession(self.database)

    def drop_database(self, name):
        self.dropped.append(name)

    def close(self):
        self.closed = True


def test_preflight_skips_without_staging_uri(monkeypatch, capsys):
    monkeypatch.delenv("NEXUS_STAGING_MONGO_URI", raising=False)
    monkeypatch.setattr(
        preflight,
        "MongoClient",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not connect")),
    )

    assert preflight.main() == 2
    assert "not configured" in capsys.readouterr().out


def test_preflight_verifies_commit_rollback_and_cleans_up(monkeypatch, capsys):
    client = FakeClient("mongodb://staging-secret.example")
    monkeypatch.setenv("NEXUS_STAGING_MONGO_URI", "mongodb://staging-secret.example")
    monkeypatch.setattr(preflight, "MongoClient", lambda *_args, **_kwargs: client)

    assert preflight.main() == 0

    output = capsys.readouterr().out
    assert "PASS: MongoDB 8.0.test; topology: replica set." in output
    assert "multi-collection transaction committed" in output
    assert "rolled back both writes" in output
    assert "staging-secret" not in output
    assert client.database.collections["first"].find_one({"_id": "commit-probe"})
    assert client.database.collections["second"].find_one({"_id": "commit-probe"})
    assert client.database.collections["first"].find_one({"_id": "abort-probe"}) is None
    assert client.database.collections["second"].find_one({"_id": "abort-probe"}) is None
    assert len(client.dropped) == 1
    assert client.closed is True


def test_preflight_rejects_standalone_topology_and_cleans_up(monkeypatch, capsys):
    client = FakeClient("mongodb://staging-secret.example")
    client.command = lambda name: {} if name == "hello" else {"version": "8.0.test"}
    client.admin.command = client.command
    monkeypatch.setenv("NEXUS_STAGING_MONGO_URI", "mongodb://staging-secret.example")
    monkeypatch.setattr(preflight, "MongoClient", lambda *_args, **_kwargs: client)

    assert preflight.main() == 1
    output = capsys.readouterr().out
    assert "not a replica set or sharded cluster" in output
    assert "staging-secret" not in output
    assert len(client.dropped) == 1
    assert client.closed is True
