import re
from functools import lru_cache

from app.core.settings import get_settings


class SimpleReranker:
    """规则式轻量 rerank。"""

    reranker_name = "rule_based_reranker"

    def rerank(self, question: str, hits: list[dict], top_k: int) -> list[dict]:
        """对检索候选做二次排序，突出表格命中和关键词重合。"""
        question_tokens = self._tokenize(question)
        question_looks_like_table = any(keyword in question for keyword in ["表", "合计", "金额", "数值", "余额", "多少"])
        question_looks_like_amount = self._question_looks_like_amount_request(question)
        question_looks_like_title = self._looks_like_title_question(question)
        question_looks_like_explanation = self._looks_like_explanation_question(question)
        target_entity = self._extract_query_entity(question)
        focus_terms = self._extract_focus_terms(question)
        requested_columns = self._extract_requested_columns(question)
        rescored: list[dict] = []

        for hit in hits:
            score = float(hit.get("score", 0.0))
            content = hit.get("content", "")
            overlap = len(set(question_tokens) & set(self._tokenize(content)))
            overlap_bonus = min(0.25, overlap * 0.02)
            table_bonus = 0.12 if question_looks_like_table and bool(hit.get("is_table")) else 0.0
            numeric_bonus = 0.16 if question_looks_like_table and bool(re.search(r"\d", content)) else 0.0
            numeric_penalty = -0.1 if question_looks_like_table and not re.search(r"\d", content) else 0.0
            text_row_bonus = 0.45 if hit.get("block_type") == "text_row" or "[type=text_row]" in content else 0.0
            structured_table_bonus = self._structured_table_bonus(
                hit.get("block_type", ""),
                question_looks_like_amount,
                requested_columns,
                content,
            )
            focus_bonus = self._focus_term_bonus(focus_terms, content)
            entity_bonus = 1.2 if target_entity and target_entity in content else 0.0
            entity_penalty = -0.8 if target_entity and question_looks_like_amount and target_entity not in content else 0.0
            title_bonus = 0.0
            if question_looks_like_title and self._looks_like_title_content(content):
                title_bonus += 3.0
                if hit.get("block_type", "") == "text":
                    title_bonus += 0.8
            explanation_bonus = 0.0
            if question_looks_like_explanation and self._looks_like_explanation_content(content):
                explanation_bonus += 3.0
                if hit.get("block_type", "") == "text":
                    explanation_bonus += 0.8
            dense_text_bonus = self._dense_amount_text_bonus(question, content, hit.get("block_type", ""))
            focus_line_bonus = 0.9 if self._content_has_focus_line(content, focus_terms) else 0.0
            sparse_amount_penalty = 0.0
            if target_entity and target_entity in content and question_looks_like_amount and self._count_numeric_tokens(content) < 3:
                sparse_amount_penalty = -0.9
            rescored.append(
                {
                    **hit,
                    "score": round(
                        score
                        + overlap_bonus
                        + table_bonus
                        + numeric_bonus
                        + numeric_penalty
                        + text_row_bonus
                        + structured_table_bonus
                        + focus_bonus
                        + entity_bonus
                        + entity_penalty
                        + title_bonus
                        + explanation_bonus
                        + dense_text_bonus
                        + focus_line_bonus
                        + sparse_amount_penalty,
                        4,
                    ),
                }
            )

        rescored.sort(key=lambda item: item["score"], reverse=True)
        return rescored[:top_k]

    def _tokenize(self, text: str) -> list[str]:
        lowered = text.lower()
        words = re.findall(r"[a-z0-9_]+", lowered)
        cjk_chars = [char for char in lowered if "\u4e00" <= char <= "\u9fff"]
        return words + cjk_chars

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

    def _looks_like_title_question(self, question: str) -> bool:
        return "标题" in question or "项目标题" in question

    def _looks_like_explanation_question(self, question: str) -> bool:
        return any(keyword in question for keyword in ["时间维度", "按什么", "如何分析", "怎么分析"])

    def _looks_like_title_content(self, content: str) -> bool:
        return bool(re.search(r"(^|\n)([1-9]\d{0,2})\s+[^\d\s][^\n|]{1,20}", content))

    def _looks_like_explanation_content(self, content: str) -> bool:
        return any(keyword in content for keyword in ["按到期日分析", "到期日分析", "未经折现的合同现金流量"])

    def _content_has_focus_line(self, content: str, focus_terms: list[str]) -> bool:
        for term in focus_terms:
            if not term:
                continue
            if re.search(rf"(^|\n)\s*{re.escape(term)}", content):
                return True
        return False

    def _dense_amount_text_bonus(self, question: str, content: str, block_type: str) -> float:
        if block_type != "text":
            return 0.0
        focus_terms = self._extract_focus_terms(question)
        if not any(term and term in content for term in focus_terms):
            return 0.0
        numeric_count = self._count_numeric_tokens(content)
        if numeric_count >= 6:
            return 1.1
        return 0.0


class BgeReranker:
    """BGE-reranker 精排器。"""

    reranker_name = "bge_reranker_large"

    def __init__(self) -> None:
        settings = get_settings()
        if not settings.bge_reranker_path:
            raise RuntimeError("未配置 RAG_B_BGE_RERANKER_PATH。")

        try:
            from FlagEmbedding import FlagReranker
        except ImportError as exc:  # pragma: no cover - 依赖缺失时的保护
            raise RuntimeError("当前环境缺少 FlagEmbedding，无法加载 BGE-reranker。") from exc

        self.model_path = settings.bge_reranker_path
        self._model = FlagReranker(
            self.model_path,
            use_fp16=False,
            batch_size=8,
            max_length=512,
        )

    def rerank(self, question: str, hits: list[dict], top_k: int) -> list[dict]:
        if not hits:
            return []

        pairs = [[question, hit.get("content", "")] for hit in hits]
        scores = self._model.compute_score(pairs)
        if not isinstance(scores, list):
            scores = [scores]

        rescored = []
        target_entity = self._extract_query_entity(question)
        question_looks_like_amount = self._question_looks_like_amount_request(question)
        question_looks_like_title = self._looks_like_title_question(question)
        question_looks_like_explanation = self._looks_like_explanation_question(question)
        focus_terms = self._extract_focus_terms(question)
        requested_columns = self._extract_requested_columns(question)
        for hit, rerank_score in zip(hits, scores):
            content = hit.get("content", "")
            base_score = float(hit.get("score", 0.0))
            rerank_bonus = max(0.0, float(rerank_score)) / 10.0
            lexical_bonus = self._lexical_focus_bonus(question, content)
            entity_bonus = 1.2 if target_entity and target_entity in content else 0.0
            entity_penalty = -0.9 if target_entity and question_looks_like_amount and target_entity not in content else 0.0
            text_row_bonus = 0.55 if hit.get("block_type") == "text_row" or "[type=text_row]" in content else 0.0
            structured_table_bonus = self._structured_table_bonus(
                hit.get("block_type", ""),
                question_looks_like_amount,
                requested_columns,
                content,
            )
            focus_bonus = self._focus_term_bonus(focus_terms, content)
            direct_focus_line_bonus = self._direct_focus_line_bonus(content, focus_terms)
            malformed_amount_penalty = self._malformed_amount_penalty(question, content, hit.get("block_type", ""))
            title_bonus = 0.0
            if question_looks_like_title and self._looks_like_title_content(content):
                title_bonus += 3.0
                if hit.get("block_type", "") == "text":
                    title_bonus += 0.8
            explanation_bonus = 0.0
            if question_looks_like_explanation and self._looks_like_explanation_content(content):
                explanation_bonus += 3.0
                if hit.get("block_type", "") == "text":
                    explanation_bonus += 0.8
            dense_text_bonus = self._dense_amount_text_bonus(question, content, hit.get("block_type", ""))
            focus_line_bonus = 0.9 if self._content_has_focus_line(content, focus_terms) else 0.0
            sparse_amount_penalty = 0.0
            if (
                target_entity
                and target_entity in content
                and question_looks_like_amount
                and self._count_numeric_tokens(content) < 3
            ):
                sparse_amount_penalty = -1.0
            normalized_score = round(
                base_score
                + rerank_bonus
                + lexical_bonus
                + entity_bonus
                + entity_penalty
                + text_row_bonus
                + direct_focus_line_bonus
                + title_bonus
                + explanation_bonus
                + dense_text_bonus
                + focus_line_bonus
                + malformed_amount_penalty
                + sparse_amount_penalty,
                4,
            )
            normalized_score = round(
                normalized_score + structured_table_bonus + focus_bonus,
                4,
            )
            rescored.append({**hit, "score": normalized_score, "rerank_score": float(rerank_score)})

        rescored.sort(key=lambda item: item["score"], reverse=True)
        return rescored[:top_k]

    def _lexical_focus_bonus(self, question: str, content: str) -> float:
        question_looks_like_table = any(keyword in question for keyword in ["表", "合计", "金额", "数值", "余额", "多少"])
        focus_terms = self._extract_focus_terms(question)
        matched_terms = [term for term in focus_terms if term in content]
        bonus = 0.0

        if matched_terms:
            bonus += min(0.9, max(len(term) for term in matched_terms) * 0.05)

        if question_looks_like_table and re.search(r"\d", content):
            bonus += 0.28
        elif question_looks_like_table:
            bonus -= 0.12

        page_match = re.search(r"第\s*(\d+)\s*页", question)
        if page_match and f"第{page_match.group(1)}页" in re.sub(r"\s+", "", content):
            bonus += 0.9

        return round(bonus, 4)

    def _extract_focus_terms(self, question: str) -> list[str]:
        normalized = (
            question.replace("？", "")
            .replace("?", "")
            .replace("。", "")
            .replace("，", "")
            .strip()
        )
        terms: list[str] = []

        for suffix in ["是多少", "为多少", "有多少", "是什么", "多少"]:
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

        terms.extend(re.findall(r"([^\s]+?(?:合同金额|合约金额|金融负债|项目标题|标题|期间|金额|余额|合计))", normalized))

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

    def _focus_term_bonus(self, focus_terms: list[str], content: str) -> float:
        matched_terms = [term for term in focus_terms if term and term in content]
        if not matched_terms:
            return 0.0
        return min(1.6, max(len(term) for term in matched_terms) * 0.08)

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
            "table_row": 0.95,
            "text_row": 0.55,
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

    def _looks_like_title_question(self, question: str) -> bool:
        return "标题" in question or "项目标题" in question

    def _looks_like_explanation_question(self, question: str) -> bool:
        return any(keyword in question for keyword in ["时间维度", "按什么", "如何分析", "怎么分析"])

    def _looks_like_title_content(self, content: str) -> bool:
        return bool(re.search(r"(^|\n)([1-9]\d{0,2})\s+[^\d\s][^\n|]{1,20}", content))

    def _looks_like_explanation_content(self, content: str) -> bool:
        return any(keyword in content for keyword in ["按到期日分析", "到期日分析", "未经折现的合同现金流量"])

    def _content_has_focus_line(self, content: str, focus_terms: list[str]) -> bool:
        for term in focus_terms:
            if not term:
                continue
            if re.search(rf"(^|\n)\s*{re.escape(term)}", content):
                return True
        return False

    def _direct_focus_line_bonus(self, content: str, focus_terms: list[str]) -> float:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        for term in focus_terms:
            if not term:
                continue
            for line in lines:
                if line.startswith(term):
                    return 1.6
                if f"项目：{term}" in line or f"子项目：{term}" in line or f"被投资单位名称：{term}" in line:
                    return 0.9
        return 0.0

    def _malformed_amount_penalty(self, question: str, content: str, block_type: str) -> float:
        if block_type not in {"table_row", "table_group"}:
            return 0.0
        if "应付合约金额" in question and "应付合约金额" in content and "合计：(" in content:
            return -2.4
        return 0.0

    def _dense_amount_text_bonus(self, question: str, content: str, block_type: str) -> float:
        if block_type != "text":
            return 0.0
        focus_terms = self._extract_focus_terms(question)
        if not any(term and term in content for term in focus_terms):
            return 0.0
        numeric_count = self._count_numeric_tokens(content)
        if numeric_count >= 6:
            return 1.1
        return 0.0


@lru_cache(maxsize=1)
def build_reranker():
    """优先返回 BGE-reranker，不可用时回退到规则版。"""
    try:
        return BgeReranker()
    except Exception:
        return SimpleReranker()
