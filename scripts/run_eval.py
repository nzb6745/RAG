import argparse
import json
import shutil
import sys
import uuid
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.paths import ensure_data_dirs, get_eval_dir, get_parsed_dir, get_upload_dir
from app.ingest.chunker import Chunker
from app.ingest.pdf_parser import PdfParser
from app.retrieve.vector_store import build_vector_store
from app.schemas.query_schema import QueryRequest
from app.services.query_service import QueryService


DEFAULT_QUESTIONS = Path("data/eval/sample_assignment_questions.json")
DEFAULT_SAMPLE_PDF = Path("data/sample_assignment.pdf")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行固定问题集评估。")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_SAMPLE_PDF, help="待评估的 PDF 文件路径。")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS, help="固定问题集 JSON 路径。")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="评估输出 JSON 路径，默认写入 data/eval/。",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ensure_data_dirs()

    pdf_path = args.pdf.resolve()
    questions_path = args.questions.resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"未找到 PDF 文件：{pdf_path}")
    if not questions_path.exists():
        raise FileNotFoundError(f"未找到问题集文件：{questions_path}")

    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    document_id = f"eval-{uuid.uuid4().hex[:8]}"
    upload_path = _copy_to_upload_dir(pdf_path, document_id)
    output_dir = get_parsed_dir() / document_id
    output_dir.mkdir(parents=True, exist_ok=True)

    parser = PdfParser()
    chunker = Chunker()
    store = build_vector_store()
    service = QueryService()

    parsed = parser.parse(document_id, upload_path, output_dir)
    parsed_md_path = output_dir / "parsed.md"
    parsed_json_path = output_dir / "parsed.json"
    parsed_md_path.write_text(parsed.markdown, encoding="utf-8")
    parsed_json_path.write_text(json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    chunks = chunker.chunk_document(parsed, output_dir)
    store.upsert_document(document_id, chunks)

    results = []
    for item in questions:
        response = service.ask(QueryRequest(document_id=document_id, question=item["question"], top_k=3))
        actual_pages = [citation.page_no for citation in response.citations]
        hit_expected_page = (
            item["expected_page_no"] in actual_pages
            if item["expected_page_no"] is not None
            else response.refusal_reason is not None
        )
        refusal_matches = bool(response.refusal_reason) == bool(item["expected_refusal"])
        answer_contains_hint = item["expected_answer_hint"] in response.answer if item["expected_answer_hint"] else True
        table_hit = any(citation.is_table for citation in response.citations)
        results.append(
            {
                "question_id": item["question_id"],
                "question": item["question"],
                "expected_answer_hint": item["expected_answer_hint"],
                "expected_page_no": item["expected_page_no"],
                "expected_refusal": item["expected_refusal"],
                "is_table_question": item["is_table_question"],
                "answer": response.answer,
                "confidence": response.confidence,
                "needs_human_check": response.needs_human_check,
                "refusal_reason": response.refusal_reason,
                "retrieval_backend": response.retrieval_backend,
                "reranker_name": response.reranker_name,
                "actual_pages": actual_pages,
                "hit_expected_page": hit_expected_page,
                "answer_contains_hint": answer_contains_hint,
                "refusal_matches": refusal_matches,
                "table_hit": table_hit,
                "citations": [citation.model_dump() for citation in response.citations],
            }
        )

    summary = {
        "document_id": document_id,
        "pdf_path": str(pdf_path),
        "pdf_type": parsed.pdf_type,
        "parser_name": parsed.parser_name,
        "chunk_count": len(chunks),
        "table_chunk_count": len([chunk for chunk in chunks if chunk.get("is_table")]),
        "question_count": len(results),
        "page_hit_count": sum(1 for item in results if item["hit_expected_page"]),
        "refusal_match_count": sum(1 for item in results if item["refusal_matches"]),
        "answer_hint_match_count": sum(1 for item in results if item["answer_contains_hint"]),
        "table_question_hit_count": sum(1 for item in results if not item["is_table_question"] or item["table_hit"]),
        "retrieval_backend": results[0]["retrieval_backend"] if results else store.backend_metadata.get("effective_backend"),
        "reranker_name": results[0]["reranker_name"] if results else "",
    }

    payload = {
        "summary": summary,
        "results": results,
        "parsed_md_path": str(parsed_md_path),
        "parsed_json_path": str(parsed_json_path),
        "chunks_path": str(output_dir / "chunks.json"),
    }

    output_path = args.output.resolve() if args.output else get_eval_dir() / f"{document_id}_result.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({"output_path": str(output_path), "summary": summary}, ensure_ascii=False, indent=2))


def _copy_to_upload_dir(pdf_path: Path, document_id: str) -> Path:
    document_dir = get_upload_dir() / document_id
    document_dir.mkdir(parents=True, exist_ok=True)
    target_path = document_dir / pdf_path.name
    shutil.copy2(pdf_path, target_path)
    return target_path


if __name__ == "__main__":
    main()
