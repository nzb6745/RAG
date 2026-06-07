import json
import logging
import shutil
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.core.paths import get_parsed_dir, get_upload_dir
from app.ingest.chunker import Chunker
from app.ingest.pdf_parser import PdfParser
from app.retrieve.vector_store import build_vector_store
from app.schemas.import_schema import ImportResponse, ImportTaskAcceptedResponse, ImportTaskStatusResponse
from app.services.import_task_store import ImportTaskStore


logger = logging.getLogger(__name__)


class ImportService:
    """导入服务。"""

    def __init__(self) -> None:
        self.parser = PdfParser()
        self.chunker = Chunker()
        self.store = build_vector_store()
        self.task_store = ImportTaskStore()

    def import_pdf(self, file: UploadFile) -> ImportResponse:
        """同步处理 PDF 上传并建立索引。"""
        self._validate_pdf(file)

        document_id = str(uuid.uuid4())
        upload_path = self._save_upload(file, document_id)
        output_dir = get_parsed_dir() / document_id
        output_dir.mkdir(parents=True, exist_ok=True)
        return self._run_import_pipeline(document_id, file.filename, upload_path, output_dir)

    def create_import_task(self, file: UploadFile) -> ImportTaskAcceptedResponse:
        """创建异步导入任务并立即返回 task_id。"""
        self._validate_pdf(file)

        task_id = str(uuid.uuid4())
        document_id = str(uuid.uuid4())
        upload_path = self._save_upload(file, document_id)
        output_dir = get_parsed_dir() / document_id
        output_dir.mkdir(parents=True, exist_ok=True)
        task = self.task_store.create_task(
            task_id=task_id,
            document_id=document_id,
            file_name=file.filename,
            upload_path=upload_path,
            output_dir=output_dir,
        )
        return ImportTaskAcceptedResponse(**self._public_task_payload(task))

    def run_import_task(self, task_id: str) -> None:
        """后台执行异步导入任务。"""
        task = self.task_store.get_task(task_id)
        if task is None:
            logger.error("导入任务不存在，无法执行: %s", task_id)
            return

        try:
            result = self._run_import_pipeline(
                task["document_id"],
                task["file_name"],
                Path(task["upload_path"]),
                Path(task["output_dir"]),
                task_id=task_id,
            )
            self.task_store.mark_completed(task_id, self._model_dump(result))
        except Exception as exc:  # pragma: no cover
            logger.exception("导入任务执行失败: %s", task_id)
            self.task_store.mark_failed(task_id, str(exc))

    def get_task_status(self, task_id: str) -> ImportTaskStatusResponse:
        """读取异步导入任务状态。"""
        task = self.task_store.get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="未找到对应的导入任务。")
        return ImportTaskStatusResponse(**self._public_task_payload(task))

    def _run_import_pipeline(
        self,
        document_id: str,
        file_name: str,
        upload_path: Path,
        output_dir: Path,
        *,
        task_id: str | None = None,
    ) -> ImportResponse:
        if task_id is not None:
            self.task_store.mark_step_running(task_id, "parsing_pdf", "正在调用解析链路处理 PDF。")

        parsed = self.parser.parse(document_id, upload_path, output_dir)
        parsed_md_path = output_dir / "parsed.md"
        parsed_json_path = output_dir / "parsed.json"
        parsed_md_path.write_text(parsed.markdown, encoding="utf-8")
        parsed_json_path.write_text(json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

        if task_id is not None:
            self.task_store.mark_step_completed(
                task_id,
                "parsing_pdf",
                f"PDF 解析完成，解析器={parsed.parser_name}，类型={parsed.pdf_type}。",
            )
            self.task_store.mark_step_running(task_id, "chunking", "正在按结构化结果生成 chunk。")

        chunks = self.chunker.chunk_document(parsed, output_dir)

        if task_id is not None:
            self.task_store.mark_step_completed(task_id, "chunking", f"Chunk 生成完成，共 {len(chunks)} 条。")

        if task_id is not None and not chunks:
            self.task_store.mark_step_completed(task_id, "embedding", "当前文档未生成可入库 chunk，跳过向量化。")
            self.task_store.mark_step_completed(task_id, "vector_upserting", "当前文档未生成可入库 chunk，跳过入库。")
        else:
            self.store.upsert_document(document_id, chunks, status_callback=self._build_status_callback(task_id))

        return ImportResponse(
            document_id=document_id,
            file_name=file_name,
            pdf_type=parsed.pdf_type,
            parser_name=parsed.parser_name,
            parse_strategy=parsed.parse_metadata.get("parse_strategy", ""),
            chunk_count=len(chunks),
            vector_backend=self.store.backend_metadata.get("effective_backend", self.store.backend_name),
            parsed_md_path=str(parsed_md_path),
            parsed_json_path=str(parsed_json_path),
            chunks_path=str(output_dir / "chunks.json"),
        )

    def _save_upload(self, file: UploadFile, document_id: str) -> Path:
        """保存上传文件。"""
        document_dir = get_upload_dir() / document_id
        document_dir.mkdir(parents=True, exist_ok=True)
        target_path = document_dir / file.filename
        with target_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        return target_path

    def _build_status_callback(self, task_id: str | None):
        if task_id is None:
            return None

        def callback(step_key: str, step_status: str, message: str) -> None:
            if step_status == "running":
                self.task_store.mark_step_running(task_id, step_key, message)
                return
            if step_status == "completed":
                self.task_store.mark_step_completed(task_id, step_key, message)
                return
            raise ValueError(f"不支持的步骤状态: {step_status}")

        return callback

    def _public_task_payload(self, task: dict) -> dict:
        payload = dict(task)
        payload.pop("upload_path", None)
        payload.pop("output_dir", None)
        return payload

    def _validate_pdf(self, file: UploadFile) -> None:
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="当前仅支持 PDF 文件。")

    def _model_dump(self, model) -> dict:
        if hasattr(model, "model_dump"):
            return model.model_dump()
        return model.dict()
