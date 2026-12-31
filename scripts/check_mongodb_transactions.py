"""Verify MongoDB transaction support against a staging connection.

Run only on the staging service with NEXUS_STAGING_MONGO_URI set. The probe
creates a uniquely named temporary database, verifies a committed two-document
transaction and an aborted transaction, then drops the database. It never
prints the connection string, hosts, usernames, or credentials.
"""
import os
import sys
import uuid

from pymongo import MongoClient
from pymongo.errors import PyMongoError
from pymongo.write_concern import WriteConcern


def main():
    uri = os.environ.get("NEXUS_STAGING_MONGO_URI")
    if not uri:
        print("SKIP: NEXUS_STAGING_MONGO_URI is not configured.")
        return 2

    client = MongoClient(
        uri,
        appname="Nexus-staging-transaction-preflight",
        serverSelectionTimeoutMS=10_000,
        connectTimeoutMS=10_000,
    )
    database = client[f"nexus_transaction_preflight_{uuid.uuid4().hex}"]
    first = database.get_collection("first", write_concern=WriteConcern("majority"))
    second = database.get_collection("second", write_concern=WriteConcern("majority"))

    try:
        hello = client.admin.command("hello")
        if hello.get("setName"):
            topology = "replica set"
        elif hello.get("msg") == "isdbgrid":
            topology = "sharded cluster"
        else:
            print("FAIL: the staging MongoDB endpoint is not a replica set or sharded cluster.")
            return 1

        build_info = client.admin.command("buildInfo")
        version = build_info.get("version", "unknown")

        def commit_probe(session):
            first.insert_one({"_id": "commit-probe"}, session=session)
            second.insert_one({"_id": "commit-probe"}, session=session)

        with client.start_session() as session:
            session.with_transaction(
                commit_probe,
                write_concern=WriteConcern("majority"),
            )

        if first.find_one({"_id": "commit-probe"}) is None:
            raise RuntimeError("committed transaction was not visible in first collection")
        if second.find_one({"_id": "commit-probe"}) is None:
            raise RuntimeError("committed transaction was not visible in second collection")

        class ExpectedAbort(Exception):
            pass

        with client.start_session() as session:
            try:
                with session.start_transaction(write_concern=WriteConcern("majority")):
                    first.insert_one({"_id": "abort-probe"}, session=session)
                    second.insert_one({"_id": "abort-probe"}, session=session)
                    raise ExpectedAbort
            except ExpectedAbort:
                pass

        if first.find_one({"_id": "abort-probe"}) is not None:
            raise RuntimeError("aborted transaction left a document in first collection")
        if second.find_one({"_id": "abort-probe"}) is not None:
            raise RuntimeError("aborted transaction left a document in second collection")

        print(f"PASS: MongoDB {version}; topology: {topology}.")
        print("PASS: majority-acknowledged multi-collection transaction committed.")
        print("PASS: aborted transaction rolled back both writes.")
        return 0
    except (PyMongoError, RuntimeError) as exc:
        # Deliberately expose only the exception class; driver messages can
        # contain deployment details and must not be copied into service logs.
        print(f"FAIL: transaction preflight failed ({type(exc).__name__}).")
        return 1
    finally:
        try:
            client.drop_database(database.name)
        except PyMongoError:
            print("WARNING: temporary preflight database cleanup failed.")
        client.close()


if __name__ == "__main__":
    sys.exit(main())
