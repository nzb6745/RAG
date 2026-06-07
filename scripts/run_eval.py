import argparse
import json
import os
import shutil
import sys
import uuid
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core.paths import ensure_data_dirs, get_eval_dir, get_parsed_dir, get_upload_dir
from app.core.settings import get_settings
from app.ingest.chunker import Chunker
from app.ingest.pdf_parser import PdfParser
from app.schemas.query_schema import Citation, QueryRequest, QueryResponse
from app.services.query_service import QueryService


DEFAULT_QUESTIONS = Path("data/eval/sample_assignment_questions.json")
DEFAULT_SAMPLE_PDF = Path("data/agent开发作业样本.pdf")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行固定问题集评估。")
    parser.add_argument("--pdf", type=Path, default=DEFAULT_SAMPLE_PDF, help="待评估的 PDF 文件路径。")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS, help="固定问题集 JSON 路径。")
    parser.add_argument("--output", type=Path, default=None, help="评估输出 JSON 路径，默认写入 data/eval/。")
    parser.add_argument("--top-k", type=int, default=5, help="最终返回给答案生成与评估的证据条数。")
    parser.add_argument("--require-milvus", action="store_true", help="要求必须走 Milvus 主链，禁止自动回退到 local。")
    parser.add_argument("--min-page-hit", type=int, default=None, help="最低页码命中题数阈值。")
    parser.add_argument("--min-answer-hit", type=int, default=None, help="最低答案命中题数阈值。")
    parser.add_argument("--min-question-pass", type=int, default=None, help="最低逐题通过数阈值。")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ensure_data_dirs()
    _apply_eval_backend_policy(args.require_milvus)

    pdf_path = args.pdf.resolve()
    questions_path = args.questions.resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(f"未找到 PDF 文件：{pdf_path}")
    if not questions_path.exists():
        raise FileNotFoundError(f"未找到问题集文件：{questions_path}")

    raw_questions = json.loads(questions_path.read_text(encoding="utf-8-sig"))
    questions = [_normalize_question_item(item) for item in raw_questions]
    thresholds = _build_thresholds(questions, args)

    document_id = f"eval-{uuid.uuid4().hex[:8]}"
    upload_path = _copy_to_upload_dir(pdf_path, document_id)
    output_dir = get_parsed_dir() / document_id
    output_dir.mkdir(parents=True, exist_ok=True)

    parser = PdfParser()
    chunker = Chunker()
    service = QueryService()

    parsed = parser.parse(document_id, upload_path, output_dir)
    parsed_md_path = output_dir / "parsed.md"
    parsed_json_path = output_dir / "parsed.json"
    parsed_md_path.write_text(parsed.markdown, encoding="utf-8")
    parsed_json_path.write_text(json.dumps(parsed.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    chunks = chunker.chunk_document(parsed, output_dir)
    service.store.upsert_document(document_id, chunks)

    results = []
    for item in questions:
        response = service.ask(QueryRequest(document_id=document_id, question=item["问题"], top_k=args.top_k))
        results.append(_evaluate_single_question(item, response))

    summary = _build_summary(
        document_id=document_id,
        pdf_path=pdf_path,
        parsed=parsed,
        chunks=chunks,
        results=results,
        thresholds=thresholds,
        service=service,
    )

    payload = {
        "评估摘要": summary,
        "逐题结果": results,
        "解析Markdown路径": str(parsed_md_path),
        "解析JSON路径": str(parsed_json_path),
        "切片JSON路径": str(output_dir / "chunks.json"),
    }

    output_path = args.output.resolve() if args.output else get_eval_dir() / f"{document_id}_result.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    console_payload = {
        "输出文件": str(output_path),
        "评估摘要": summary,
    }
    print(json.dumps(console_payload, ensure_ascii=False, indent=2))

    if not summary["是否通过"]:
        raise SystemExit(1)


def _apply_eval_backend_policy(require_milvus: bool) -> None:
    if not require_milvus:
        get_settings.cache_clear()
        return

    os.environ["RAG_B_VECTOR_BACKEND"] = "milvus"
    os.environ["RAG_B_ALLOW_LOCAL_FALLBACK"] = "false"
    get_settings.cache_clear()


def _ensure_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def _normalize_question_item(item: dict) -> dict:
    expected_answer_contains = _ensure_list(item.get("期望答案包含"))
    if not expected_answer_contains:
        hint = str(item.get("expected_answer_hint", "")).strip()
        if hint:
            expected_answer_contains = [hint]

    expected_primary_terms = _ensure_list(item.get("期望主证据包含"))
    expected_any_terms = _ensure_list(item.get("期望任一证据包含"))
    expected_primary_block_types = _ensure_list(item.get("期望主证据块类型"))

    groups = _ensure_list(item.get("评估分组"))
    is_table_question = bool(item.get("是否表格题", item.get("is_table_question", False)))
    if is_table_question and "表格金额抽取" not in groups:
        groups.append("表格金额抽取")
    if (expected_primary_terms or expected_any_terms) and "证据一致性" not in groups:
        groups.append("证据一致性")

    return {
        "题目编号": str(item.get("题目编号") or item.get("question_id") or "").strip(),
        "问题": str(item.get("问题") or item.get("question") or "").strip(),
        "期望答案包含": expected_answer_contains,
        "期望页码": item.get("期望页码", item.get("expected_page_no")),
        "期望拒答": bool(item.get("期望拒答", item.get("expected_refusal", False))),
        "是否表格题": is_table_question,
        "评估分组": groups,
        "期望主证据包含": expected_primary_terms,
        "期望任一证据包含": expected_any_terms,
        "期望主证据块类型": expected_primary_block_types,
    }


def _build_thresholds(questions: list[dict], args: argparse.Namespace) -> dict:
    page_applicable = sum(1 for item in questions if item["期望页码"] is not None)
    answer_applicable = sum(1 for item in questions if item["期望答案包含"])
    total_questions = len(questions)

    default_page_hit = min(page_applicable, max(4, page_applicable - 1)) if page_applicable else 0
    default_answer_hit = min(answer_applicable, max(5, answer_applicable - 1)) if answer_applicable else 0
    default_question_pass = min(total_questions, max(5, total_questions - 2)) if total_questions else 0

    return {
        "最低页码命中题数": args.min_page_hit if args.min_page_hit is not None else default_page_hit,
        "最低答案命中题数": args.min_answer_hit if args.min_answer_hit is not None else default_answer_hit,
        "最低逐题通过数": args.min_question_pass if args.min_question_pass is not None else default_question_pass,
        "要求Milvus主链": bool(args.require_milvus),
    }


def _compact_text(text: str) -> str:
    return " ".join(str(text).split())


def _compact_number_text(text: str) -> str:
    compact = _compact_text(text)
    return compact.replace(",", "").replace("，", "")


def _text_contains_term(text: str, term: str) -> bool:
    if not term:
        return True
    text_value = str(text or "")
    term_value = str(term or "")
    if any(char.isdigit() for char in term_value):
        return _compact_number_text(term_value) in _compact_number_text(text_value)
    return _compact_text(term_value) in _compact_text(text_value)


def _text_contains_all_terms(text: str, terms: list[str]) -> bool | None:
    if not terms:
        return None
    return all(_text_contains_term(text, term) for term in terms)


def _citations_to_text(citations: list[Citation]) -> str:
    return "\n".join(citation.quote for citation in citations)


def _citation_to_chinese(citation: Citation) -> dict:
    return {
        "切片ID": citation.chunk_id,
        "页码": citation.page_no,
        "分数": float(citation.score),
        "来源文件": citation.source_file,
        "证据内容": citation.quote,
        "是否表格": citation.is_table,
        "块类型": citation.block_type,
        "是否主证据": citation.is_primary,
    }


def _evaluate_single_question(question_item: dict, response: QueryResponse) -> dict:
    citations = response.citations
    actual_pages = [citation.page_no for citation in citations]
    all_citation_text = _citations_to_text(citations)
    primary_citation = response.primary_citation
    primary_quote = primary_citation.quote if primary_citation else ""
    primary_block_type = primary_citation.block_type if primary_citation else ""

    if question_item["期望页码"] is None:
        page_match = None
    else:
        page_match = question_item["期望页码"] in actual_pages

    refusal_match = bool(response.refusal_reason) == bool(question_item["期望拒答"])
    answer_match = _text_contains_all_terms(response.answer, question_item["期望答案包含"])
    table_hit = any(citation.is_table for citation in citations) if question_item["是否表格题"] else None
    primary_term_match = _text_contains_all_terms(primary_quote, question_item["期望主证据包含"])
    citation_consistency_match = _text_contains_all_terms(all_citation_text, question_item["期望任一证据包含"])

    if question_item["期望主证据块类型"]:
        primary_block_type_match = primary_block_type in question_item["期望主证据块类型"]
    else:
        primary_block_type_match = None

    checks = [
        refusal_match,
        page_match,
        answer_match,
        table_hit,
        primary_term_match,
        citation_consistency_match,
        primary_block_type_match,
    ]
    passed = all(check is not False for check in checks)

    return {
        "题目编号": question_item["题目编号"],
        "问题": question_item["问题"],
        "评估分组": question_item["评估分组"],
        "期望答案包含": question_item["期望答案包含"],
        "期望页码": question_item["期望页码"],
        "期望拒答": question_item["期望拒答"],
        "回答": response.answer,
        "置信度": response.confidence,
        "需要人工复核": response.needs_human_check,
        "拒答原因": response.refusal_reason,
        "检索后端": response.retrieval_backend,
        "重排器": response.reranker_name,
        "命中页码列表": actual_pages,
        "检查项": {
            "命中期望页码": page_match,
            "拒答符合预期": refusal_match,
            "答案命中": answer_match,
            "表格证据命中": table_hit,
            "主证据块类型符合预期": primary_block_type_match,
            "主证据包含检查": primary_term_match,
            "证据一致性检查": citation_consistency_match,
        },
        "是否通过": passed,
        "主证据": _citation_to_chinese(primary_citation) if primary_citation else None,
        "引用证据": [_citation_to_chinese(citation) for citation in citations],
    }


def _count_true(results: list[dict], check_name: str) -> int:
    return sum(1 for item in results if item["检查项"].get(check_name) is True)


def _count_applicable(results: list[dict], check_name: str) -> int:
    return sum(1 for item in results if item["检查项"].get(check_name) is not None)


def _build_group_summary(results: list[dict]) -> dict:
    groups: dict[str, dict] = {}
    for item in results:
        for group_name in item.get("评估分组", []):
            group = groups.setdefault(group_name, {"总题数": 0, "通过题数": 0})
            group["总题数"] += 1
            if item["是否通过"]:
                group["通过题数"] += 1
    return groups


def _build_summary(*, document_id: str, pdf_path: Path, parsed, chunks: list[dict], results: list[dict], thresholds: dict, service: QueryService) -> dict:
    page_hit_count = _count_true(results, "命中期望页码")
    page_applicable_count = _count_applicable(results, "命中期望页码")
    answer_hit_count = _count_true(results, "答案命中")
    answer_applicable_count = _count_applicable(results, "答案命中")
    refusal_match_count = _count_true(results, "拒答符合预期")
    table_hit_count = _count_true(results, "表格证据命中")
    table_applicable_count = _count_applicable(results, "表格证据命中")
    primary_hit_count = _count_true(results, "主证据包含检查")
    primary_applicable_count = _count_applicable(results, "主证据包含检查")
    citation_consistency_count = _count_true(results, "证据一致性检查")
    citation_consistency_applicable_count = _count_applicable(results, "证据一致性检查")
    question_pass_count = sum(1 for item in results if item["是否通过"])
    passed = (
        page_hit_count >= thresholds["最低页码命中题数"]
        and answer_hit_count >= thresholds["最低答案命中题数"]
        and question_pass_count >= thresholds["最低逐题通过数"]
        and (not thresholds["要求Milvus主链"] or service.store.backend_metadata.get("effective_backend") == "milvus")
    )

    return {
        "文档ID": document_id,
        "PDF路径": str(pdf_path),
        "PDF类型": parsed.pdf_type,
        "解析器": parsed.parser_name,
        "Chunk总数": len(chunks),
        "表格Chunk数": len([chunk for chunk in chunks if chunk.get("is_table")]),
        "问题总数": len(results),
        "有页码预期题数": page_applicable_count,
        "命中页码题数": page_hit_count,
        "有答案命中预期题数": answer_applicable_count,
        "答案命中题数": answer_hit_count,
        "拒答符合题数": refusal_match_count,
        "表格题数": table_applicable_count,
        "表格证据命中题数": table_hit_count,
        "主证据检查题数": primary_applicable_count,
        "主证据命中题数": primary_hit_count,
        "证据一致性检查题数": citation_consistency_applicable_count,
        "证据一致性命中题数": citation_consistency_count,
        "逐题通过数": question_pass_count,
        "专项统计": _build_group_summary(results),
        "检索后端": results[0]["检索后端"] if results else service.store.backend_metadata.get("effective_backend"),
        "重排器": results[0]["重排器"] if results else service.reranker.reranker_name,
        "阈值": thresholds,
        "是否通过": passed,
    }


def _copy_to_upload_dir(pdf_path: Path, document_id: str) -> Path:
    document_dir = get_upload_dir() / document_id
    document_dir.mkdir(parents=True, exist_ok=True)
    target_path = document_dir / pdf_path.name
    shutil.copy2(pdf_path, target_path)
    return target_path


if __name__ == "__main__":
    main()
