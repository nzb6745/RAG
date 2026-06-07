from app.retrieve.local_store import LocalVectorStore
from app.retrieve.vector_store import build_vector_store


def test_build_vector_store_falls_back_to_local_on_milvus_bootstrap_error(monkeypatch):
    monkeypatch.setenv("RAG_B_VECTOR_BACKEND", "milvus")
    monkeypatch.setenv("RAG_B_ALLOW_LOCAL_FALLBACK", "true")

    class BrokenMilvusStore:
        def __init__(self) -> None:
            raise ValueError("mock milvus bootstrap failure")

    monkeypatch.setattr("app.retrieve.vector_store.MilvusVectorStore", BrokenMilvusStore)

    store = build_vector_store()

    assert isinstance(store, LocalVectorStore)
    assert store.backend_metadata["requested_backend"] == "milvus"
    assert store.backend_metadata["fallback_used"] is True
    assert "bootstrap failure" in store.backend_metadata["fallback_reason"]


def test_build_vector_store_raises_when_local_fallback_disabled(monkeypatch):
    monkeypatch.setenv("RAG_B_VECTOR_BACKEND", "milvus")
    monkeypatch.setenv("RAG_B_ALLOW_LOCAL_FALLBACK", "false")

    class BrokenMilvusStore:
        def __init__(self) -> None:
            raise ValueError("mock milvus bootstrap failure")

    monkeypatch.setattr("app.retrieve.vector_store.MilvusVectorStore", BrokenMilvusStore)

    try:
        build_vector_store()
    except ValueError as exc:
        assert "bootstrap failure" in str(exc)
    else:  # pragma: no cover - 防御式断言
        raise AssertionError("当禁用 local fallback 时，应直接抛出异常。")
