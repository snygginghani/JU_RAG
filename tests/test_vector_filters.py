"""Scope restrictions must be sent to Chroma before nearest-neighbour selection."""
from app.pipeline.vectorstore import VectorStore


def test_exclusions_combine_with_focused_document_filter():
    class Collection:
        def count(self): return 100
        def query(self, **kwargs):
            self.where = kwargs["where"]
            return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}
    store = VectorStore()
    store._kb = Collection()
    focused = {"doc_id": {"$in": [7, 8]}}
    assert store.search([1.0], where=focused, exclude_doc_ids={8, 9}) == []
    assert store._kb.where == {"$and": [focused, {"doc_id": {"$nin": [8, 9]}}]}
    store.search([1.0], exclude_doc_ids={9})
    assert store._kb.where == {"doc_id": {"$nin": [9]}}


def test_large_upserts_are_bounded():
    class Collection:
        sizes = []
        def upsert(self, **kwargs): self.sizes.append(len(kwargs["ids"]))
    store = VectorStore()
    store._kb = Collection()
    records = [{"id": str(i), "embedding": [1.0], "document": "Synthetic", "metadata": {"doc_id": 1}} for i in range(2100)]
    assert store.add_records(records) == 2100
    assert store._kb.sizes == [1000, 1000, 100]
