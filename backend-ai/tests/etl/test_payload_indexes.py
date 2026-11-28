"""Tests for Qdrant payload index creation."""

from src.etl.load_task import ETLLoadTask


class _Collections:
    def __init__(self, names):
        self.collections = [type("C", (), {"name": n})() for n in names]


class _FakeClient:
    def __init__(self, existing=(), fail_index=None):
        self.existing = list(existing)
        self.fail_index = fail_index
        self.created_collections = []
        self.indexes = []

    def get_collections(self):
        return _Collections(self.existing)

    def create_collection(self, collection_name, vectors_config):
        self.created_collections.append(collection_name)
        self.existing.append(collection_name)

    def create_payload_index(self, collection_name, field_name, field_schema):
        if field_name == self.fail_index:
            raise RuntimeError("index already exists")
        self.indexes.append((collection_name, field_name, field_schema))


def _service(client):
    service = ETLLoadTask()
    service._get_qdrant = lambda: client
    return service


def test_new_collection_gets_all_payload_indexes():
    client = _FakeClient()
    _service(client)._ensure_collection(vector_size=768)

    assert client.created_collections == [ETLLoadTask.COLLECTION_NAME]
    indexed = {field for _, field, _ in client.indexes}
    assert indexed == set(ETLLoadTask.PAYLOAD_INDEXES)


def test_existing_collection_still_gets_indexes():
    client = _FakeClient(existing=[ETLLoadTask.COLLECTION_NAME])
    _service(client)._ensure_collection(vector_size=768)

    assert client.created_collections == []
    assert {field for _, field, _ in client.indexes} == set(
        ETLLoadTask.PAYLOAD_INDEXES
    )


def test_index_failure_does_not_abort_the_load():
    client = _FakeClient(fail_index="year")
    _service(client)._ensure_collection(vector_size=768)

    indexed = {field for _, field, _ in client.indexes}
    assert "year" not in indexed
    assert "company_id" in indexed
