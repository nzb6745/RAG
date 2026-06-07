import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    """应用配置。"""

    app_name: str
    host: str
    port: int
    data_dir: str
    max_chunk_size: int
    min_chunk_size: int
    top_k: int
    use_mineru: bool
    vector_backend: str
    allow_local_fallback: bool
    milvus_uri: str
    milvus_token: str
    milvus_db_name: str
    milvus_collection: str
    mineru_executable_path: str
    mineru_pipeline_model_dir: str
    mineru_vlm_model_dir: str
    bge_m3_path: str
    bge_reranker_path: str
    openai_api_key: str
    openai_api_base: str
    llm_default_model: str
    llm_timeout_seconds: float


def _to_bool(value: str, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """读取环境变量并缓存配置。"""
    return Settings(
        app_name=os.getenv("RAG_B_APP_NAME", "RAG_B"),
        host=os.getenv("RAG_B_HOST", "0.0.0.0"),
        port=int(os.getenv("RAG_B_PORT", "8000")),
        data_dir=os.getenv("RAG_B_DATA_DIR", "data"),
        max_chunk_size=int(os.getenv("RAG_B_MAX_CHUNK_SIZE", "800")),
        min_chunk_size=int(os.getenv("RAG_B_MIN_CHUNK_SIZE", "200")),
        top_k=int(os.getenv("RAG_B_TOP_K", "6")),
        use_mineru=_to_bool(os.getenv("RAG_B_USE_MINERU"), True),
        vector_backend=os.getenv("RAG_B_VECTOR_BACKEND", "milvus").strip().lower(),
        allow_local_fallback=_to_bool(os.getenv("RAG_B_ALLOW_LOCAL_FALLBACK"), True),
        milvus_uri=os.getenv("RAG_B_MILVUS_URI", "http://127.0.0.1:19530"),
        milvus_token=os.getenv("RAG_B_MILVUS_TOKEN", ""),
        milvus_db_name=os.getenv("RAG_B_MILVUS_DB_NAME", "default"),
        milvus_collection=os.getenv("RAG_B_MILVUS_COLLECTION", "rag_b_chunks"),
        mineru_executable_path=os.getenv("RAG_B_MINERU_EXECUTABLE", ""),
        mineru_pipeline_model_dir=os.getenv("RAG_B_MINERU_PIPELINE_MODEL_DIR", ""),
        mineru_vlm_model_dir=os.getenv("RAG_B_MINERU_VLM_MODEL_DIR", ""),
        bge_m3_path=os.getenv("RAG_B_BGE_M3_PATH", ""),
        bge_reranker_path=os.getenv("RAG_B_BGE_RERANKER_PATH", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        openai_api_base=os.getenv("OPENAI_API_BASE", ""),
        llm_default_model=os.getenv("LLM_DEFAULT_MODEL", "qwen-flash"),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
    )
