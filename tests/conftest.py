from pathlib import Path

import pytest

from app.core.settings import get_settings


@pytest.fixture(autouse=True)
def _reset_settings(monkeypatch):
    """为每个测试重置配置，保证结果稳定。"""
    monkeypatch.setenv("RAG_B_VECTOR_BACKEND", "local")
    monkeypatch.setenv("RAG_B_ALLOW_LOCAL_FALLBACK", "true")
    monkeypatch.setenv("RAG_B_USE_MINERU", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def tmp_path() -> Path:
    """使用项目内临时目录，避免系统临时目录权限问题。"""
    base_dir = Path(__file__).resolve().parents[1] / "data" / "test_tmp"
    base_dir.mkdir(parents=True, exist_ok=True)
    target_dir = base_dir / "case_chunker"
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir
