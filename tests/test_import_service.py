import io
import json
from pathlib import Path

from fastapi import UploadFile

from app.core.settings import get_settings
from app.ingest.models import ParsedDocument, ParsedPage
from app.services.import_service import ImportService


def test_import_service_async_task_status_flow(monkeypatch, tmp_path):
    data_dir = tmp_path / "task_status_data"
    monkeypatch.setenv("RAG_B_DATA_DIR", str(data_dir))
    get_settings.cache_clear()

    service = ImportService()

    parsed = ParsedDocument(
        document_id="doc-async",
        source_file="demo.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="# 第1页\n示例正文",
        pages=[ParsedPage(page_no=1, text="示例正文")],
        parse_metadata={"parse_strategy": "mineru_content_list_with_pypdf_text_layer"},
    )

    chunks = [
        {
            "chunk_id": "chunk-1",
            "document_id": "doc-async",
            "content": "示例正文",
            "page_no": 1,
            "source_file": "demo.pdf",
            "section_title": "第1页",
            "block_id": "block-1",
            "block_type": "text",
            "is_table": False,
        }
    ]

    def fake_parse(document_id: str, pdf_path: Path, output_dir: Path) -> ParsedDocument:
        return ParsedDocument(
            document_id=document_id,
            source_file="demo.pdf",
            pdf_type=parsed.pdf_type,
            parser_name=parsed.parser_name,
            markdown=parsed.markdown,
            pages=parsed.pages,
            parse_metadata=parsed.parse_metadata,
        )

    def fake_chunk_document(parsed_document: ParsedDocument, output_dir: Path) -> list[dict]:
        (output_dir / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        return [{**chunk, "document_id": parsed_document.document_id} for chunk in chunks]

    def fake_upsert(document_id: str, chunk_items: list[dict], status_callback=None) -> None:
        assert document_id
        assert chunk_items
        if status_callback is not None:
            status_callback("embedding", "running", "正在生成向量。")
            status_callback("embedding", "completed", "向量生成完成。")
            status_callback("vector_upserting", "running", "正在写入向量库。")
            status_callback("vector_upserting", "completed", "向量库写入完成。")

    monkeypatch.setattr(service.parser, "parse", fake_parse)
    monkeypatch.setattr(service.chunker, "chunk_document", fake_chunk_document)
    monkeypatch.setattr(service.store, "upsert_document", fake_upsert)

    upload = UploadFile(filename="demo.pdf", file=io.BytesIO(b"%PDF-1.4 test"))
    accepted = service.create_import_task(upload)

    created = service.get_task_status(accepted.task_id)
    assert created.status == "queued"
    assert created.current_step == "uploaded"
    assert created.steps[0].status == "completed"

    service.run_import_task(accepted.task_id)

    finished = service.get_task_status(accepted.task_id)
    assert finished.status == "completed"
    assert finished.current_step == "completed"
    assert finished.result is not None
    assert finished.result.chunk_count == 1
    assert [step.status for step in finished.steps] == [
        "completed",
        "completed",
        "completed",
        "completed",
        "completed",
    ]
