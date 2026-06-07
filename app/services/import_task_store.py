import json
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from app.core.paths import get_task_dir


STEP_DEFINITIONS = (
    ("uploaded", "文件上传"),
    ("parsing_pdf", "解析 PDF"),
    ("chunking", "生成 Chunk"),
    ("embedding", "词嵌入转向量"),
    ("vector_upserting", "向量库入库"),
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ImportTaskStore:
    """导入任务状态存储。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, dict] = {}

    def create_task(
        self,
        *,
        task_id: str,
        document_id: str,
        file_name: str,
        upload_path: Path,
        output_dir: Path,
    ) -> dict:
        timestamp = _utc_now()
        task_dir = get_task_dir() / task_id
        task_dir.mkdir(parents=True, exist_ok=True)
        status_path = task_dir / "status.json"
        task = {
            "task_id": task_id,
            "document_id": document_id,
            "file_name": file_name,
            "upload_path": str(upload_path),
            "output_dir": str(output_dir),
            "status": "queued",
            "current_step": "uploaded",
            "created_at": timestamp,
            "updated_at": timestamp,
            "error_message": None,
            "result": None,
            "status_path": str(status_path),
            "steps": self._build_initial_steps(timestamp),
        }
        task["steps"][0]["status"] = "completed"
        task["steps"][0]["message"] = "PDF 已上传并保存到本地。"

        with self._lock:
            self._tasks[task_id] = task
            self._write_task_unlocked(task)
            return deepcopy(task)

    def get_task(self, task_id: str) -> dict | None:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is not None:
                return deepcopy(task)

            loaded = self._read_task_from_disk(task_id)
            if loaded is None:
                return None

            self._tasks[task_id] = loaded
            return deepcopy(loaded)

    def mark_step_running(self, task_id: str, step_key: str, message: str) -> dict:
        return self._update_task(task_id, lambda task: self._apply_step(task, step_key, "running", message, "running"))

    def mark_step_completed(self, task_id: str, step_key: str, message: str) -> dict:
        return self._update_task(task_id, lambda task: self._apply_step(task, step_key, "completed", message, "running"))

    def mark_failed(self, task_id: str, error_message: str) -> dict:
        def updater(task: dict) -> None:
            timestamp = _utc_now()
            task["status"] = "failed"
            task["updated_at"] = timestamp
            task["error_message"] = error_message

            current_step = task.get("current_step", "")
            for step in task["steps"]:
                if step["key"] == current_step and step["status"] == "running":
                    step["status"] = "failed"
                    step["message"] = error_message
                    step["updated_at"] = timestamp
                    break

        return self._update_task(task_id, updater)

    def mark_completed(self, task_id: str, result: dict) -> dict:
        def updater(task: dict) -> None:
            timestamp = _utc_now()
            task["status"] = "completed"
            task["current_step"] = "completed"
            task["updated_at"] = timestamp
            task["error_message"] = None
            task["result"] = result

        return self._update_task(task_id, updater)

    def _build_initial_steps(self, timestamp: str) -> list[dict]:
        return [
            {
                "key": key,
                "label": label,
                "status": "pending",
                "message": "等待执行",
                "updated_at": timestamp,
            }
            for key, label in STEP_DEFINITIONS
        ]

    def _apply_step(
        self,
        task: dict,
        step_key: str,
        step_status: str,
        message: str,
        task_status: str,
    ) -> None:
        timestamp = _utc_now()
        task["status"] = task_status
        task["current_step"] = step_key
        task["updated_at"] = timestamp
        task["error_message"] = None

        for step in task["steps"]:
            if step["key"] != step_key:
                continue
            step["status"] = step_status
            step["message"] = message
            step["updated_at"] = timestamp
            return

        raise KeyError(f"未知导入步骤：{step_key}")

    def _update_task(self, task_id: str, updater) -> dict:
        with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                task = self._read_task_from_disk(task_id)
                if task is None:
                    raise KeyError(task_id)
                self._tasks[task_id] = task

            updater(task)
            self._write_task_unlocked(task)
            return deepcopy(task)

    def _task_status_path(self, task_id: str) -> Path:
        return get_task_dir() / task_id / "status.json"

    def _read_task_from_disk(self, task_id: str) -> dict | None:
        status_path = self._task_status_path(task_id)
        if not status_path.exists():
            return None
        return json.loads(status_path.read_text(encoding="utf-8"))

    def _write_task_unlocked(self, task: dict) -> None:
        status_path = Path(task["status_path"])
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
