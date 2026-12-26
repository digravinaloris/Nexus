"""Streaming JSON serialization helpers for MongoDB backups."""

import json


def write_collection_json(archive, collection_name, documents):
    """Write a Mongo cursor to a ZIP entry without materializing the collection."""
    encoder = json.JSONEncoder(default=str, indent=2)
    with archive.open(f"{collection_name}.json", "w") as entry:
        entry.write(b"[")
        first = True
        for document in documents:
            if first:
                entry.write(b"\n")
                first = False
            else:
                entry.write(b",\n")

            # Only the current document is encoded at once; the cursor remains
            # lazy even when a collection contains a large number of records.
            for line in encoder.encode(document).splitlines():
                entry.write(b"  ")
                entry.write(line.encode("utf-8"))
                entry.write(b"\n")
        if not first:
            entry.write(b"]")
        else:
            entry.write(b"]")
