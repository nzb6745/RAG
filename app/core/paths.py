from pathlib import Path

from app.core.settings import get_settings


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def get_data_dir() -> Path:
    return PROJECT_ROOT / get_settings().data_dir


def get_upload_dir() -> Path:
    return get_data_dir() / "uploads"


def get_parsed_dir() -> Path:
    return get_data_dir() / "parsed"


def get_index_dir() -> Path:
    return get_data_dir() / "index"


def get_task_dir() -> Path:
    return get_data_dir() / "tasks"


def get_eval_dir() -> Path:
    return get_data_dir() / "eval"


def get_web_dir() -> Path:
    return PROJECT_ROOT / "web"


def ensure_data_dirs() -> None:
    """确保数据目录存在。"""
    for path in [
        get_data_dir(),
        get_upload_dir(),
        get_parsed_dir(),
        get_index_dir(),
        get_task_dir(),
        get_eval_dir(),
        get_web_dir(),
    ]:
        path.mkdir(parents=True, exist_ok=True)
