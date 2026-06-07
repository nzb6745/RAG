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
                confidence=generated["confidence"],
                needs_human_check=generated["needs_human_check"],
                refusal_reason=generated["refusal_reason"],
                retrieval_backend=self.store.backend_metadata.get("effective_backend", self.store.backend_name),
                reranker_name=self.reranker.reranker_name,
            )

        hits = reranked_hits[:top_k]
        citations = [
            Citation(
                chunk_id=hit["chunk_id"],
                page_no=hit["page_no"],
                score=float(hit["score"]),
                source_file=hit["source_file"],
                quote=hit["content"][:200],
                is_table=bool(hit.get("is_table", False)),
            )
            for hit in hits
        ]
        guardrail_result = self.guardrail.evaluate(request.question, reranked_hits)
        generated = self.generator.generate(request.question, reranked_hits, guardrail_result)

        return QueryResponse(
            document_id=request.document_id,
            question=request.question,
            answer=generated["answer"],
            citations=citations,
            confidence=generated["confidence"],
            needs_human_check=generated["needs_human_check"],
            refusal_reason=generated["refusal_reason"],
            retrieval_backend=self.store.backend_metadata.get("effective_backend", self.store.backend_name),
            reranker_name=self.reranker.reranker_name,
        )
