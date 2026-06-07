from app.answer.generator import AnswerGenerator
from app.core.settings import get_settings
from app.guardrail.checker import GuardrailChecker
from app.retrieve.reranker import build_reranker
from app.retrieve.vector_store import build_vector_store
from app.schemas.query_schema import Citation, QueryRequest, QueryResponse


class QueryService:
    """查询服务。"""

    def __init__(self) -> None:
        self.store = build_vector_store()
        self.reranker = build_reranker()
        self.guardrail = GuardrailChecker()
        self.generator = AnswerGenerator()

    def ask(self, request: QueryRequest) -> QueryResponse:
        """执行检索、回答与自检。"""
        top_k = request.top_k or get_settings().top_k
        candidate_limit = max(top_k * 4, 6)
        hits = self.store.search(request.document_id, request.question, candidate_limit)
        reranked_hits = self.reranker.rerank(request.question, hits, candidate_limit)
        if not reranked_hits:
            guardrail_result = self.guardrail.evaluate(request.question, [])
            generated = self.generator.generate(request.question, [], guardrail_result)
            return QueryResponse(
                document_id=request.document_id,
                question=request.question,
                answer=generated["answer"],
                citations=[],
                primary_citation=None,
                confidence=generated["confidence"],
                needs_human_check=generated["needs_human_check"],
                refusal_reason=generated["refusal_reason"],
                retrieval_backend=self.store.backend_metadata.get("effective_backend", self.store.backend_name),
                reranker_name=self.reranker.reranker_name,
            )

        final_hits = self._prepare_final_hits(request.question, reranked_hits, top_k)
        citations = [
            Citation(
                chunk_id=hit["chunk_id"],
                page_no=hit["page_no"],
                score=float(hit["score"]),
                source_file=hit["source_file"],
                quote=hit["content"],
                is_table=bool(hit.get("is_table", False)),
                block_type=hit.get("block_type", ""),
                is_primary=index == 0,
            )
            for index, hit in enumerate(final_hits)
        ]
        guardrail_result = self.guardrail.evaluate(request.question, final_hits)
        generated = self.generator.generate(request.question, final_hits, guardrail_result)

        return QueryResponse(
            document_id=request.document_id,
            question=request.question,
            answer=generated["answer"],
            citations=citations,
            primary_citation=citations[0] if citations else None,
            confidence=generated["confidence"],
            needs_human_check=generated["needs_human_check"],
            refusal_reason=generated["refusal_reason"],
            retrieval_backend=self.store.backend_metadata.get("effective_backend", self.store.backend_name),
            reranker_name=self.reranker.reranker_name,
        )

    def _prepare_final_hits(self, question: str, hits: list[dict], top_k: int) -> list[dict]:
        ranked_hits = list(hits)
        target_entity = self._extract_query_entity(question)
        focus_terms = self._extract_focus_terms(question)
        requested_columns = self._extract_requested_columns(question)

        def priority_key(hit: dict) -> tuple[int, int, int, int, int, float]:
            content = hit.get("content", "")
            block_type = hit.get("block_type", "")
            entity_match = int(bool(target_entity) and target_entity in content)
            focus_hit = int(any(term and term in content for term in focus_terms))
            focus_match = max((len(term) for term in focus_terms if term and term in content), default=0)
            column_match = sum(1 for column in requested_columns if f"{column}：" in content or f"{column}:" in content)
            block_priority = {
                "table_row": 4,
                "text_row": 3,
                "table_group": 2,
                "table_summary": 1,
            }.get(block_type, 0)
            return (focus_hit, entity_match, column_match, block_priority, focus_match, float(hit.get("score", 0.0)))

        ranked_hits.sort(key=priority_key, reverse=True)
        return ranked_hits[:top_k]

    def _extract_query_entity(self, question: str) -> str:
        normalized = " ".join(question.split()).strip()
        for marker in [" 把这个企业", " 把这个公司", "把这个企业", "把这个公司"]:
            if marker in normalized:
                return normalized.split(marker, 1)[0].strip(" ，,。?")
        if "的" in normalized:
            candidate = normalized.split("的", 1)[0].strip(" ，,。?")
            if len(candidate) >= 2 and not candidate.startswith("第"):
                return candidate
        return ""

    def _extract_focus_terms(self, question: str) -> list[str]:
        normalized = (
            question.replace("？", "")
            .replace("?", "")
            .replace("。", "")
            .replace("，", "")
            .strip()
        )
        terms: list[str] = []

        for suffix in ["是多少", "为多少", "有多少", "是什么"]:
            if normalized.endswith(suffix):
                focus = normalized[: -len(suffix)].strip(" ：:")
                if focus:
                    terms.append(focus)

        for delimiter in ["：", ":"]:
            if delimiter in normalized:
                tail = self._strip_question_suffix(normalized.split(delimiter)[-1].strip())
                if len(tail) >= 2:
                    terms.append(tail)

        for marker in ["中的", "中", "里", "内", "项下"]:
            if marker in normalized:
                tail = self._strip_question_suffix(normalized.split(marker)[-1].strip(" ，,：:"))
                if len(tail) >= 2:
                    terms.append(tail)

        entity = self._extract_query_entity(question)
        if entity:
            terms.append(entity)

        unique_terms: list[str] = []
        for term in sorted(terms, key=len, reverse=True):
            if term and term not in unique_terms:
                unique_terms.append(term)
        return unique_terms

    def _extract_requested_columns(self, question: str) -> list[str]:
        column_names = [
            "即期偿还",
            "3个月内",
            "3个月至1年",
            "1至5年",
            "5年以上",
            "无期限",
            "合计",
            "本期增加",
            "本期减少",
            "本年增加",
            "本年减少",
            "2024年12月31日",
            "2025年6月30日",
            "2024年1月1日",
        ]
        return [column for column in column_names if column in question]

    def _strip_question_suffix(self, text: str) -> str:
        stripped = text.strip()
        for suffix in ["是多少", "为多少", "有多少", "是什么", "多少"]:
            if stripped.endswith(suffix):
                return stripped[: -len(suffix)].strip(" ：:")
        return stripped
