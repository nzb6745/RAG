import math
import re

try:
    from pymilvus import DataType, MilvusClient
except ImportError:  # pragma: no cover - 依赖可选
    DataType = None
    MilvusClient = None

from app.core.settings import get_settings
from app.retrieve.embedder import get_embedder


class MilvusVectorStore:
    """Milvus 主检索后端。"""

    backend_name = "milvus"
    vector_field_name = "embedding"
    primary_field_name = "chunk_id"
    output_fields = [
        "chunk_id",
        "document_id",
        "content",
        "page_no",
        "source_file",
        "section_title",
        "block_id",
        "block_type",
        "is_table",
    ]

    def __init__(self) -> None:
        settings = get_settings()
        if MilvusClient is None or DataType is None:
            raise RuntimeError("未安装 pymilvus，无法启用 Milvus 后端。")

        self.settings = settings
        self.embedder = get_embedder()
        self.backend_metadata = {
            "requested_backend": self.backend_name,
            "effective_backend": self.backend_name,
            "fallback_used": False,
            "milvus_uri": settings.milvus_uri,
            "milvus_db_name": settings.milvus_db_name,
            "milvus_collection": settings.milvus_collection,
            "embedding_model": self.embedder.model_name,
        }
        self._client = MilvusClient(
            uri=settings.milvus_uri,
            token=settings.milvus_token or None,
            db_name=settings.milvus_db_name,
        )
        self._ensure_collection()

    def upsert_document(self, document_id: str, chunks: list[dict], status_callback=None) -> None:
        """写入文档切片到 Milvus。"""
        self._ensure_collection()
        if not chunks:
            return

        if status_callback is not None:
            status_callback("embedding", "running", f"正在为 {len(chunks)} 个 chunk 生成向量。")

        self._client.delete(
            collection_name=self.settings.milvus_collection,
            filter=f'document_id == "{document_id}"',
        )

        embeddings = self.embedder.encode_documents([chunk["content"] for chunk in chunks])
        if status_callback is not None:
            status_callback("embedding", "completed", f"已完成 {len(embeddings)} 个 chunk 的向量化。")

        rows = []
        for chunk, embedding in zip(chunks, embeddings):
            rows.append(
                {
                    "chunk_id": chunk["chunk_id"],
                    "document_id": chunk["document_id"],
                    "content": chunk["content"],
                    "page_no": int(chunk["page_no"]),
                    "source_file": chunk["source_file"],
                    "section_title": chunk["section_title"],
                    "block_id": chunk.get("block_id", ""),
                    "block_type": chunk.get("block_type", ""),
                    "is_table": bool(chunk.get("is_table", False)),
                    self.vector_field_name: embedding,
                }
            )

        if status_callback is not None:
            status_callback(
                "vector_upserting",
                "running",
                f"正在写入 {len(rows)} 条记录到集合 {self.settings.milvus_collection}。",
            )

        self._client.insert(self.settings.milvus_collection, rows)
        self._client.flush(self.settings.milvus_collection)

        if status_callback is not None:
            status_callback(
                "vector_upserting",
                "completed",
                f"Milvus 入库完成，已刷新集合 {self.settings.milvus_collection}。",
            )

    def search(self, document_id: str, question: str, top_k: int) -> list[dict]:
        """执行 Milvus 向量检索，并用关键词召回补稳候选。"""
        self._ensure_collection()
        candidate_limit = max(top_k, 6)
        vector_hits = self._vector_search(document_id, question, candidate_limit)
        keyword_hits = self._keyword_search(document_id, question, candidate_limit)
        merged_hits = self._merge_hits(vector_hits, keyword_hits)
        merged_hits.sort(key=lambda item: item["score"], reverse=True)
        return merged_hits[:top_k]

    def _vector_search(self, document_id: str, question: str, limit: int) -> list[dict]:
        query_vector = self.embedder.encode_query(question)
        results = self._client.search(
            collection_name=self.settings.milvus_collection,
            data=[query_vector],
            filter=f'document_id == "{document_id}"',
            limit=limit,
            anns_field=self.vector_field_name,
            search_params={"metric_type": "COSINE", "params": {"nprobe": 10}},
            output_fields=self.output_fields,
        )

        hits: list[dict] = []
        for item in results[0] if results else []:
            entity = item.get("entity", {})
            hits.append(self._build_hit(entity, float(item.get("distance", 0.0)), "vector"))
        return hits

    def _keyword_search(self, document_id: str, question: str, limit: int) -> list[dict]:
        rows = self._client.query(
            collection_name=self.settings.milvus_collection,
            filter=f'document_id == "{document_id}"',
            output_fields=self.output_fields,
            limit=256,
        )
        question_tokens = self._tokenize(question)
        question_looks_like_table = any(keyword in question for keyword in ["表", "合计", "金额", "数值", "余额", "多少"])
        question_looks_like_amount = self._question_looks_like_amount_request(question)
        question_looks_like_title = self._looks_like_title_question(question)
        question_looks_like_explanation = self._looks_like_explanation_question(question)
        target_entity = self._extract_query_entity(question)
        focus_terms = self._extract_focus_terms(question)
        requested_columns = self._extract_requested_columns(question)
        page_anchor = self._extract_page_anchor(question)

        hits = []
        for row in rows:
            content = row.get("content", "")
            content_tokens = self._tokenize(content)
            if not question_tokens or not content_tokens:
                continue

            overlap = len(set(question_tokens) & set(content_tokens))
            if (
                overlap == 0
                and question.strip() not in content
                and not (question_looks_like_title and self._looks_like_title_content(content))
                and not (question_looks_like_explanation and self._looks_like_explanation_content(content))
            ):
                continue

            density = overlap / math.sqrt(len(set(content_tokens)) + 1)
            substring_bonus = 0.35 if question.strip() and question.strip() in content else 0.0
            has_numeric_value = bool(re.search(r"\d", content))
            numeric_bonus = 0.18 if question_looks_like_table and has_numeric_value else 0.0
            numeric_penalty = -0.12 if question_looks_like_table and not has_numeric_value else 0.0
            table_bonus = 0.1 if question_looks_like_table and bool(row.get("is_table", False)) else 0.0
            text_row_bonus = 0.5 if row.get("block_type") == "text_row" or "[type=text_row]" in content else 0.0
            structured_table_bonus = self._structured_table_bonus(
                row.get("block_type", ""),
                question_looks_like_amount,
                requested_columns,
                content,
            )
            focus_bonus = self._focus_term_bonus(focus_terms, content)
            entity_bonus = 0.0
            entity_penalty = 0.0
            if target_entity and target_entity in content:
                entity_bonus += 1.8
            elif target_entity and question_looks_like_amount:
                entity_penalty -= 0.8

            numeric_token_count = self._count_numeric_tokens(content)
            sparse_amount_penalty = 0.0
            if target_entity and target_entity in content and question_looks_like_amount and numeric_token_count < 3:
                sparse_amount_penalty -= 1.0
            page_bonus = 0.0
            if page_anchor and self._content_matches_page_anchor(content, page_anchor):
                page_bonus += 2.2
            if page_anchor and self._looks_like_title_question(question) and self._looks_like_title_content(content):
                page_bonus += 0.5
            title_bonus = 0.0
            if question_looks_like_title and self._looks_like_title_content(content):
                title_bonus += 2.4
                if row.get("block_type", "") == "text":
                    title_bonus += 0.4
            explanation_bonus = 0.0
            if question_looks_like_explanation and self._looks_like_explanation_content(content):
                explanation_bonus += 2.2
            focus_line_bonus = 0.0
            if self._content_has_focus_line(content, focus_terms):
                focus_line_bonus += 0.8
            score = round(
                density
                + substring_bonus
                + numeric_bonus
                + numeric_penalty
                + table_bonus
                + text_row_bonus
                + structured_table_bonus
                + focus_bonus
                + entity_bonus
                + entity_penalty
                + sparse_amount_penalty
                + page_bonus,
                4,
            )
            score = round(
                score
                + title_bonus
                + explanation_bonus
                + focus_line_bonus,
                4,
            )
            hits.append(self._build_hit(row, score, "keyword"))

        hits.sort(key=lambda item: item["score"], reverse=True)
        return hits[:limit]

    def _merge_hits(self, vector_hits: list[dict], keyword_hits: list[dict]) -> list[dict]:
        merged: dict[str, dict] = {}

        for hit in vector_hits:
            merged[hit["chunk_id"]] = {
                **hit,
                "vector_score": hit["score"],
                "keyword_score": 0.0,
                "retrieval_sources": ["vector"],
            }

        for hit in keyword_hits:
            existing = merged.get(hit["chunk_id"])
            if existing is None:
                merged[hit["chunk_id"]] = {
                    **hit,
                    "vector_score": 0.0,
                    "keyword_score": hit["score"],
                    "retrieval_sources": ["keyword"],
                }
                continue

            existing["keyword_score"] = max(existing.get("keyword_score", 0.0), hit["score"])
            existing["retrieval_sources"] = sorted(set(existing.get("retrieval_sources", [])) | {"keyword"})

        for item in merged.values():
            fusion_bonus = 0.12 if len(item.get("retrieval_sources", [])) > 1 else 0.0
            item["score"] = round(item.get("vector_score", 0.0) + item.get("keyword_score", 0.0) + fusion_bonus, 4)

        return list(merged.values())

    def _build_hit(self, entity: dict, score: float, source: str) -> dict:
        return {
            "chunk_id": entity.get("chunk_id"),
            "document_id": entity.get("document_id"),
            "content": entity.get("content", ""),
            "page_no": int(entity.get("page_no", 0)),
            "source_file": entity.get("source_file", ""),
            "section_title": entity.get("section_title", ""),
            "block_id": entity.get("block_id", ""),
            "block_type": entity.get("block_type", ""),
            "is_table": bool(entity.get("is_table", False)),
            "score": float(score),
            "retrieval_source": source,
        }

    def _tokenize(self, text: str) -> list[str]:
        lowered = text.lower()
        words = re.findall(r"[a-z0-9_]+", lowered)
        cjk_chars = [char for char in lowered if "\u4e00" <= char <= "\u9fff"]
        bigrams = [f"{cjk_chars[index]}{cjk_chars[index + 1]}" for index in range(len(cjk_chars) - 1)]
        return words + cjk_chars + bigrams

    def _ensure_collection(self) -> None:
        if self._client.has_collection(self.settings.milvus_collection):
            return

        schema = self._client.create_schema(auto_id=False, enable_dynamic_field=False)
        schema.add_field(
            field_name=self.primary_field_name,
            datatype=DataType.VARCHAR,
            is_primary=True,
            max_length=128,
        )
        schema.add_field(field_name="document_id", datatype=DataType.VARCHAR, max_length=128)
        schema.add_field(field_name="content", datatype=DataType.VARCHAR, max_length=65535)
        schema.add_field(field_name="page_no", datatype=DataType.INT64)
        schema.add_field(field_name="source_file", datatype=DataType.VARCHAR, max_length=512)
        schema.add_field(field_name="section_title", datatype=DataType.VARCHAR, max_length=512)
        schema.add_field(field_name="block_id", datatype=DataType.VARCHAR, max_length=128)
        schema.add_field(field_name="block_type", datatype=DataType.VARCHAR, max_length=32)
        schema.add_field(field_name="is_table", datatype=DataType.BOOL)
        schema.add_field(
            field_name=self.vector_field_name,
            datatype=DataType.FLOAT_VECTOR,
            dim=self.embedder.dimension,
        )

        index_params = self._client.prepare_index_params()
        index_params.add_index(
            field_name=self.vector_field_name,
            index_type="AUTOINDEX",
            metric_type="COSINE",
        )

        self._client.create_collection(
            collection_name=self.settings.milvus_collection,
            schema=schema,
            index_params=index_params,
        )
        self._client.load_collection(self.settings.milvus_collection)

    def _extract_page_anchor(self, question: str) -> str:
        match = re.search(r"第\s*(\d+)\s*页", question)
        return match.group(1) if match else ""

    def _content_matches_page_anchor(self, content: str, page_anchor: str) -> bool:
        compact = re.sub(r"\s+", "", content)
        return f"第{page_anchor}页" in compact

    def _looks_like_title_question(self, question: str) -> bool:
        return "标题" in question or "项目标题" in question

    def _looks_like_explanation_question(self, question: str) -> bool:
        return any(keyword in question for keyword in ["时间维度", "按什么", "如何分析", "怎么分析"])

    def _looks_like_title_content(self, content: str) -> bool:
        return bool(re.search(r"(^|\n)([1-9]\d{0,2})\s+[^\d\s][^\n|]{1,20}", content))

    def _looks_like_explanation_content(self, content: str) -> bool:
        return any(keyword in content for keyword in ["按到期日分析", "到期日分析", "未经折现的合同现金流量"])

    def _question_looks_like_amount_request(self, question: str) -> bool:
        keywords = ["账面价值", "本期增加", "本期减少", "本年增加", "本年减少", "金额", "余额", "多少"]
        return any(keyword in question for keyword in keywords)

    def _extract_query_entity(self, question: str) -> str:
        normalized = re.sub(r"\s+", " ", question).strip()
        for marker in [" 把这个企业", " 把这个公司", "把这个企业", "把这个公司"]:
            if marker in normalized:
                entity = normalized.split(marker, 1)[0].strip(" ，,。?")
                if len(entity) >= 2:
                    return entity
        row_question = any(keyword in normalized for keyword in ["账面价值", "本期增加", "本期减少", "本年增加", "本年减少", "减值准备"])
        if row_question and "的" in normalized:
            entity = normalized.split("的", 1)[0].strip(" ，,。?")
            if len(entity) >= 2 and not entity.startswith("第"):
                return entity
        return ""

    def _count_numeric_tokens(self, content: str) -> int:
        return len(re.findall(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", content))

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

    def _content_has_focus_line(self, content: str, focus_terms: list[str]) -> bool:
        for term in focus_terms:
            if not term:
                continue
            if re.search(rf"(^|\n)\s*{re.escape(term)}", content):
                return True
        return False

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

    def _focus_term_bonus(self, focus_terms: list[str], content: str) -> float:
        matched_terms = [term for term in focus_terms if term and term in content]
        if not matched_terms:
            return 0.0
        return min(1.7, max(len(term) for term in matched_terms) * 0.08)

    def _structured_table_bonus(
        self,
        block_type: str,
        amount_question: bool,
        requested_columns: list[str],
        content: str,
    ) -> float:
        if not amount_question:
            return 0.0

        bonus = {
            "table_row": 0.9,
            "text_row": 0.45,
            "table_group": 0.3,
            "table_summary": 0.12,
        }.get(block_type, 0.0)

        if requested_columns and block_type == "table_row":
            matched_columns = sum(1 for column in requested_columns if f"{column}：" in content or f"{column}:" in content)
            bonus += matched_columns * 0.2

        return bonus

    def _strip_question_suffix(self, text: str) -> str:
        stripped = text.strip()
        for suffix in ["是多少", "为多少", "有多少", "是什么", "多少"]:
            if stripped.endswith(suffix):
                return stripped[: -len(suffix)].strip(" ：:")
        return stripped
