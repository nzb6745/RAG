import json
import math
import re

from app.core.paths import ensure_data_dirs, get_index_dir


class LocalVectorStore:
    """本地轻量检索后端。"""

    placeholder_markers = (
        "未提取到文本",
        "建议启用 OCR",
        "该页未提取到正文",
        "该文档未提取到正文",
    )

    def __init__(
        self,
        *,
        requested_backend: str = "local",
        fallback_reason: str | None = None,
    ) -> None:
        ensure_data_dirs()
        self.index_path = get_index_dir() / "local_index.json"
        self.backend_name = "local"
        self.backend_metadata = {
            "requested_backend": requested_backend,
            "effective_backend": self.backend_name,
            "fallback_used": requested_backend != self.backend_name,
            "fallback_reason": fallback_reason,
        }

    def upsert_document(self, document_id: str, chunks: list[dict], status_callback=None) -> None:
        """写入或覆盖文档索引。"""
        if status_callback is not None:
            status_callback("embedding", "running", "当前使用本地索引后端，无需真实向量化，准备写入索引。")
            status_callback("embedding", "completed", "本地索引后端已跳过真实向量化步骤。")
            status_callback("vector_upserting", "running", "正在写入本地索引文件。")

        data = self._load_index()
        data[document_id] = chunks
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

        if status_callback is not None:
            status_callback("vector_upserting", "completed", "本地索引写入完成。")

    def search(self, document_id: str, question: str, top_k: int) -> list[dict]:
        """按词项重合度进行检索。"""
        data = self._load_index()
        chunks = data.get(document_id, [])
        question_tokens = self._tokenize(question)
        target_entity = self._extract_query_entity(question)
        amount_question = self._question_looks_like_amount_request(question)
        focus_terms = self._extract_focus_terms(question)
        requested_columns = self._extract_requested_columns(question)

        scored: list[dict] = []
        for chunk in chunks:
            content = chunk.get("content", "")
            content_tokens = self._tokenize(content)
            score = self._score(question, question_tokens, content, content_tokens)
            if score <= 0:
                continue
            if target_entity and target_entity in content:
                score += 1.5
            elif target_entity and amount_question:
                score -= 0.6
            score += self._focus_term_bonus(focus_terms, content)
            score += self._structured_table_bonus(chunk, amount_question, requested_columns, content)
            if ("[type=text_row]" in content or chunk.get("block_type") == "text_row") and target_entity and target_entity in content:
                score += 0.5
            if target_entity and target_entity in content and amount_question and self._count_numeric_tokens(content) < 3:
                score -= 0.9
            if self._is_placeholder_chunk(content):
                score *= 0.1
            scored.append({**chunk, "score": score})

        scored.sort(key=lambda item: item["score"], reverse=True)
        return scored[:top_k]

    def _load_index(self) -> dict:
        if not self.index_path.exists():
            return {}
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _tokenize(self, text: str) -> list[str]:
        lowered = text.lower()
        words = re.findall(r"[a-z0-9_]+", lowered)
        cjk_chars = [char for char in lowered if "\u4e00" <= char <= "\u9fff"]
        bigrams = [f"{cjk_chars[index]}{cjk_chars[index + 1]}" for index in range(len(cjk_chars) - 1)]
        return words + cjk_chars + bigrams

    def _score(
        self,
        question: str,
        question_tokens: list[str],
        content: str,
        content_tokens: list[str],
    ) -> float:
        if not question_tokens or not content_tokens:
            return 0.0
        overlap = len(set(question_tokens) & set(content_tokens))
        density = overlap / math.sqrt(len(set(content_tokens)) + 1)
        substring_bonus = 0.3 if question.strip() and question.strip() in content else 0.0
        return round(density + substring_bonus, 4)

    def _is_placeholder_chunk(self, content: str) -> bool:
        return any(marker in content for marker in self.placeholder_markers)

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
        if "的" in normalized:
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

    def _focus_term_bonus(self, focus_terms: list[str], content: str) -> float:
        matched_terms = [term for term in focus_terms if term and term in content]
        if not matched_terms:
            return 0.0
        return min(1.6, max(len(term) for term in matched_terms) * 0.08)

    def _structured_table_bonus(
        self,
        chunk: dict,
        amount_question: bool,
        requested_columns: list[str],
        content: str,
    ) -> float:
        if not amount_question:
            return 0.0

        block_type = chunk.get("block_type", "")
        bonus = {
            "table_row": 0.85,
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
