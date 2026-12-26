import io
import json
import zipfile

from services.mongo_backup import write_collection_json


def test_write_collection_json_streams_documents_into_zip():
    class LazyDocuments:
        def __init__(self):
            self.iterated = 0

        def __iter__(self):
            for document in (
                {"_id": 1, "name": "first"},
                {"_id": 2, "created_at": object()},
            ):
                self.iterated += 1
                yield document

    documents = LazyDocuments()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        write_collection_json(archive, "members", documents)

    assert documents.iterated == 2
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        payload = json.loads(archive.read("members.json"))
    assert payload[0] == {"_id": 1, "name": "first"}
    assert payload[1]["_id"] == 2
    assert payload[1]["created_at"].startswith("<object object at ")
