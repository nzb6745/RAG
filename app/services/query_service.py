import re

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
        amount_question = self._question_looks_like_amount_request(question)
        title_question = self._looks_like_title_question(question)
        explanation_question = self._looks_like_explanation_question(question)

        def priority_key(hit: dict) -> tuple:
            content = hit.get("content", "")
            block_type = hit.get("block_type", "")
            entity_match = int(bool(target_entity) and target_entity in content)
            focus_hit = int(any(term and term in content for term in focus_terms))
            focus_match = max((len(term) for term in focus_terms if term and term in content), default=0)
            column_match = sum(1 for column in requested_columns if f"{column}：" in content or f"{column}:" in content)
            line_focus_match = int(self._content_has_focus_line(content, focus_terms))
            direct_focus_line_strength = self._direct_focus_line_strength(content, focus_terms)
            title_content_match = int(title_question and self._looks_like_title_content(content))
            explanation_content_match = int(explanation_question and self._looks_like_explanation_content(content))
            numeric_token_count = self._count_numeric_tokens(content)
            numeric_sufficiency = int(
                not amount_question or numeric_token_count >= max(3, len(requested_columns) or 3)
            )
            non_malformed_match = int(not self._looks_like_malformed_amount_hit(question, content, block_type))
            if title_question:
                block_priority = {
                    "text": 5,
                    "text_row": 4,
                    "table_row": 1,
                    "table_group": 0,
                    "table_summary": 0,
                }.get(block_type, 2)
            elif amount_question:
                block_priority = {
                    "table_row": 5,
                    "text_row": 4,
                    "table_group": 3,
                    "text": 2,
                    "table_summary": 1,
                }.get(block_type, 0)
            elif explanation_question:
                block_priority = {
                    "text": 5,
                    "text_row": 4,
                    "table_row": 1,
                    "table_group": 0,
                    "table_summary": 0,
                }.get(block_type, 2)
            else:
                block_priority = {
                    "text": 4,
                    "text_row": 3,
                    "table_row": 2,
                    "table_group": 1,
                    "table_summary": 0,
                }.get(block_type, 0)
            return (
                title_content_match,
                explanation_content_match,
                focus_hit,
                entity_match,
                direct_focus_line_strength,
                non_malformed_match,
                block_priority,
                column_match,
                numeric_sufficiency,
                line_focus_match,
                focus_match,
                numeric_token_count,
                float(hit.get("score", 0.0)),
            )

        ranked_hits.sort(key=priority_key, reverse=True)
        return ranked_hits[:top_k]

    def _extract_query_entity(self, question: str) -> str:
        normalized = " ".join(question.split()).strip()
        for marker in [" 把这个企业", " 把这个公司", "把这个企业", "把这个公司"]:
            if marker in normalized:
                return normalized.split(marker, 1)[0].strip(" ，,。?")
        row_question = any(keyword in normalized for keyword in ["账面价值", "本期增加", "本期减少", "本年增加", "本年减少", "减值准备"])
        if row_question and "的" in normalized:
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

        if self._looks_like_explanation_question(question):
            terms.extend(["按到期日分析", "到期日分析", "到期日"])

        expanded_terms: list[str] = []
        for term in terms:
            expanded_terms.append(term)
            if term.endswith("合计") and len(term) > 2:
                expanded_terms.append(term[:-2].strip())

        unique_terms: list[str] = []
        for term in sorted(expanded_terms, key=len, reverse=True):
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

    def _question_looks_like_amount_request(self, question: str) -> bool:
        keywords = ["账面价值", "本期增加", "本期减少", "本年增加", "本年减少", "金额", "余额", "多少", "合计"]
        return any(keyword in question for keyword in keywords)

    def _looks_like_title_question(self, question: str) -> bool:
        return "标题" in question or "项目标题" in question

    def _looks_like_explanation_question(self, question: str) -> bool:
        return any(keyword in question for keyword in ["时间维度", "按什么", "如何分析", "怎么分析"])

    def _content_has_focus_line(self, content: str, focus_terms: list[str]) -> bool:
        for term in focus_terms:
            if not term:
                continue
            if re.search(rf"(^|\n)\s*{re.escape(term)}\b", content):
                return True
        return False

    def _direct_focus_line_strength(self, content: str, focus_terms: list[str]) -> int:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        for term in focus_terms:
            if not term:
                continue
            for line in lines:
                if f"项目：{term}" in line or f"子项目：{term}" in line or f"被投资单位名称：{term}" in line:
                    return 3
                if line.startswith(term):
                    return 2
                if term in line:
                    return 1
        return 0

    def _looks_like_malformed_amount_hit(self, question: str, content: str, block_type: str) -> bool:
        if block_type not in {"table_row", "table_group"}:
            return False
        if "应付合约金额" in question and "应付合约金额" in content and "合计：(" in content:
            return True
        return False

    def _looks_like_title_content(self, content: str) -> bool:
        return bool(re.search(r"(^|\n)([1-9]\d{0,2})\s+[^\d\s][^\n|]{1,20}", content))

    def _looks_like_explanation_content(self, content: str) -> bool:
        return any(keyword in content for keyword in ["按到期日分析", "到期日分析", "未经折现的合同现金流量"])

    def _count_numeric_tokens(self, content: str) -> int:
        return len(re.findall(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", content))

    def _strip_question_suffix(self, text: str) -> str:
        stripped = text.strip()
        for suffix in ["是多少", "为多少", "有多少", "是什么", "多少"]:
            if stripped.endswith(suffix):
                return stripped[: -len(suffix)].strip(" ：:")
        return stripped

