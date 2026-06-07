from typing import Protocol


class VectorStore(Protocol):
    """统一向量检索后端接口。"""

    backend_name: str
    backend_metadata: dict

    def upsert_document(self, document_id: str, chunks: list[dict], status_callback=None) -> None:
        """写入文档切片。"""

    def search(self, document_id: str, question: str, top_k: int) -> list[dict]:
        """检索候选切片。"""
