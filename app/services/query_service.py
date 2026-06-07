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
                quote=hit["content"][:200],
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

        def priority_key(hit: dict) -> tuple[int, int, float]:
            content = hit.get("content", "")
            block_type = hit.get("block_type", "")
            entity_match = int(bool(target_entity) and target_entity in content)
            text_row_match = int(block_type == "text_row" or "[type=text_row]" in content)
            return (entity_match, text_row_match, float(hit.get("score", 0.0)))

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
