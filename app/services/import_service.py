import json
import shutil
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.core.paths import get_parsed_dir, get_upload_dir
from app.ingest.chunker import Chunker
from app.ingest.pdf_parser import PdfParser
from app.retrieve.vector_store import build_vector_store
from app.schemas.import_schema import ImportResponse


class ImportService:
    """导入服务。"""

    def __init__(self) -> None:
        self.parser = PdfParser()
        self.chunker = Chunker()
        self.store = build_vector_store()

    def import_pdf(self, file: UploadFile) -> ImportResponse:
        """处理 PDF 上传并建立索引。"""
        if not file.filename or not file.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="当前仅支持 PDF 文件。")

        document_id = str(uuid.uuid4())
        upload_path = self._save_upload(file, document_id)
        output_dir = get_parsed_dir() / document_id
        output_dir.mkdir(parents=True, exist_ok=True)

        parsed = self.parser.parse(document_id, upload_path, output_dir)
        parsed_md_path = output_dir / "parsed.md"
        parsed_json_path = output_dir / "parsed.json"
        parsed_md_path.write_text(parsed.markdown, encoding="utf-8")
        parsed_json_path.write_text(json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

        chunks = self.chunker.chunk_document(parsed, output_dir)
        self.store.upsert_document(document_id, chunks)

        return ImportResponse(
            document_id=document_id,
            file_name=file.filename,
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
