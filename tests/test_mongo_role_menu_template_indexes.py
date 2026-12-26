"""Role-menu and template marketplace query indexes."""

from types import SimpleNamespace

import mongomock

from nexus_runtime.mongo import initialize_mongo


def test_initialize_mongo_adds_role_menu_and_template_query_indexes():
    client = mongomock.MongoClient()

    initialize_mongo(lambda *_args, **_kwargs: client, "mongodb://test", SimpleNamespace())

    expected = {
        "role_menus": {
            "idx_role_menus_message": [("message_id", 1)],
        },
        "templates": {
            "idx_templates_code": [("code", 1)],
            "idx_templates_public_latest": [("public", 1), ("created_at", -1)],
        },
    }

    for collection_name, indexes in expected.items():
        actual = client["discordbot"][collection_name].index_information()
        for index_name, key in indexes.items():
            assert actual[index_name]["key"] == key
            assert actual[index_name].get("unique") is not True
