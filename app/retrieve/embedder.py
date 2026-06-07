from __future__ import annotations

from functools import lru_cache

from app.core.settings import get_settings


class BgeM3Embedder:
    """BGE-M3 向量编码器。"""

    model_name = "bge-m3"

    def __init__(self) -> None:
        settings = get_settings()
        if not settings.bge_m3_path:
            raise RuntimeError("未配置 RAG_B_BGE_M3_PATH。")

        try:
            from FlagEmbedding import BGEM3FlagModel
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的保护
            raise RuntimeError("当前环境缺少 FlagEmbedding，无法加载 BGE-M3。") from exc

        self.model_path = settings.bge_m3_path
        self._model = BGEM3FlagModel(
            self.model_path,
            use_fp16=False,
            batch_size=8,
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        self.dimension = self._infer_dimension()

    def encode_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        embeddings = self._model.encode(texts, batch_size=min(8, len(texts)), max_length=1024)
        return [list(vector) for vector in embeddings["dense_vecs"]]

    def encode_query(self, text: str) -> list[float]:
        embeddings = self.encode_documents([text])
        if not embeddings:
            raise RuntimeError("查询文本未生成 embedding。")
        return embeddings[0]

    def _infer_dimension(self) -> int:
        sample = self.encode_documents(["dimension probe"])
        if not sample:
            raise RuntimeError("无法推断 BGE-M3 向量维度。")
        return len(sample[0])


@lru_cache(maxsize=1)
def get_embedder() -> BgeM3Embedder:
    """获取全局单例 embedding 模型。"""
    return BgeM3Embedder()
