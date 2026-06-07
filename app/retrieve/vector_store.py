import logging

from app.core.settings import get_settings
from app.retrieve.base import VectorStore
from app.retrieve.local_store import LocalVectorStore
from app.retrieve.milvus_store import MilvusVectorStore


logger = logging.getLogger(__name__)


def build_vector_store() -> VectorStore:
    """构建检索后端，默认按规划优先 Milvus。"""
    settings = get_settings()
    requested_backend = settings.vector_backend

    if requested_backend == "local":
        return LocalVectorStore(requested_backend="local")

    if requested_backend != "milvus":
        raise ValueError(f"不支持的向量后端：{requested_backend}")

    try:
        return MilvusVectorStore()
    except Exception as exc:
        if not settings.allow_local_fallback:
            raise
        logger.warning("Milvus 不可用，自动回退到 local：%s", exc)
        return LocalVectorStore(
            requested_backend="milvus",
            fallback_reason=str(exc),
        )
