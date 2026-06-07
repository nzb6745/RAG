import re

from app.answer.llm_client import LlmClient


class AnswerGenerator:
    """基于 LLM + citations 的答案生成器。"""

    def __init__(self, llm_client: LlmClient | None = None) -> None:
        self._llm_client = llm_client

    @property
    def llm_client(self) -> LlmClient:
        if self._llm_client is None:
            self._llm_client = LlmClient()
        return self._llm_client

    @llm_client.setter
    def llm_client(self, value: LlmClient) -> None:
        self._llm_client = value

    def generate(self, question: str, citations: list[dict], guardrail: dict) -> dict:
        """基于最终证据集和 guardrail 结果生成答案。"""
        prompt = self._build_prompt(question, citations, guardrail)
        answer = self.llm_client.generate(prompt)
        return {
            "answer": answer,
            "confidence": guardrail["confidence"],
            "needs_human_check": guardrail["needs_human_check"],
            "refusal_reason": guardrail.get("refusal_reason"),
        }

    def _build_prompt(self, question: str, citations: list[dict], guardrail: dict) -> str:
        refusal_reason = guardrail.get("refusal_reason")
        evidence_lines = []
        for index, citation in enumerate(citations, start=1):
            focus_excerpt = self._extract_focus_excerpt(question, citation.get("content", ""))
            exact_line_excerpt = self._extract_exact_line_excerpt(question, citation.get("content", ""))
            evidence_lines.append(
                "\n".join(
                    [
                        f"[证据{index}]",
                        f"页码: {citation.get('page_no', 0)}",
                        f"块类型: {citation.get('block_type', '') or 'unknown'}",
                        f"是否表格: {'是' if citation.get('is_table') else '否'}",
                        f"检索分数: {citation.get('score', 0.0)}",
                        f"重点摘录: {focus_excerpt}",
                        f"精确匹配行: {exact_line_excerpt}",
                        f"内容: {citation.get('content', '').strip()}",
                    ]
                )
            )

        evidence_block = "\n\n".join(evidence_lines) if evidence_lines else "无可用证据。"
        refusal_instruction = (
            f"guardrail 建议拒答，原因是：{refusal_reason}。你必须明确拒答，不能臆测答案。"
            if refusal_reason
            else "guardrail 未触发拒答。你只能基于证据回答，不能补充证据之外的信息。"
        )

        return "\n".join(
            [
                "你是 RAG_B 项目的答案生成节点。",
                "你必须严格依据给定 citations 回答问题。",
                "回答规则：",
                "1. 只能使用证据中的信息，禁止脑补。",
                "2. 如果证据不足或 guardrail 要求拒答，必须明确拒答。",
                "3. 如果可以回答，请给出简洁、直接的中文答案。",
                "4. 如果答案主要来自表格，可以在答案中说明“依据表格内容”。",
                "5. 如果问题询问某个表格行项目“是多少”，但证据中同一行包含多个字段金额，且用户没有指定单一字段，请按字段逐项列出这一行的可见金额，不要只取第一列数值。",
                "6. 不要输出思维过程，不要输出 JSON，不要编造页码或金额。",
                "7. 如果证据里同时出现多个相邻表格行，只能使用与问题中的实体、子项目或标题完全匹配的那一行。",
                "8. 如果“重点摘录”已经给出了直接匹配的问题行、标题行或解释句，优先依据“重点摘录”回答。",
                "9. 对于“XX是多少”这类表格金额题，只要证据行里同时出现了多个字段金额，就必须完整列出该行所有可见字段，不要只给合计，也不要误取上一行或下一行。",
                "10. 如果问题是在问标题，而证据里已经出现了类似“41 其他综合收益”这样的标题行，就直接返回这个标题，不要因为用户口头说的页码和解析页码不一致而拒答。",
                "11. 如果“精确匹配行”不为“无”，优先只依据“精确匹配行”回答，不要改用同一证据块中的其他行。",
                "",
                f"用户问题：{question}",
                f"guardrail 置信度：{guardrail.get('confidence', 0.0)}",
                f"是否需要人工复核：{'是' if guardrail.get('needs_human_check') else '否'}",
                refusal_instruction,
                "",
                "证据如下：",
                evidence_block,
                "",
                "现在请直接输出最终答案文本。",
            ]
        )

    def _extract_focus_excerpt(self, question: str, content: str) -> str:
        lines = [line.strip() for line in str(content).splitlines() if line.strip()]
        if not lines:
            return "无"

        snippets: list[str] = []
        focus_terms = self._extract_focus_terms(question)

        if self._looks_like_title_question(question):
            snippets.extend(line for line in lines if re.match(r"^\d+\s*[^\d\s][^\n|]{1,20}$", line))

        if self._looks_like_explanation_question(question):
            snippets.extend(
                line
                for line in lines
                if any(keyword in line for keyword in ["按到期日分析", "到期日分析", "未经折现的合同现金流量"])
            )

        for index, line in enumerate(lines):
            if any(term and term in line for term in focus_terms):
                snippets.append(line)
                if self._question_looks_like_amount_request(question) and self._count_numeric_tokens(line) < 2:
                    if index + 1 < len(lines):
                        snippets.append(lines[index + 1])

        if not snippets and self._question_looks_like_amount_request(question):
            snippets.extend(line for line in lines if self._count_numeric_tokens(line) >= 3)

        unique_snippets: list[str] = []
        for snippet in snippets:
            compact = " ".join(snippet.split())
            if compact and compact not in unique_snippets:
                unique_snippets.append(compact)

        if not unique_snippets:
            unique_snippets = [" ".join(lines[0].split())]

        return " | ".join(unique_snippets[:3])

    def _extract_exact_line_excerpt(self, question: str, content: str) -> str:
        lines = [line.strip() for line in str(content).splitlines() if line.strip()]
        focus_terms = self._extract_focus_terms(question)
        exact_lines: list[str] = []

        if self._looks_like_title_question(question):
            for line in lines:
                if re.match(r"^[1-9]\d{0,2}\s+[^\d\s][^\n|]{1,20}$", line):
                    exact_lines.append(" ".join(line.split()))

        for term in focus_terms:
            if not term:
                continue
            for line in lines:
                compact = " ".join(line.split())
                if (
                    f"项目：{term}" in compact
                    or f"子项目：{term}" in compact
                    or f"被投资单位名称：{term}" in compact
                    or compact.startswith(term)
                ):
                    exact_lines.append(compact)

        unique_lines: list[str] = []
        for line in exact_lines:
            if line and line not in unique_lines:
                unique_lines.append(line)

        if not unique_lines:
            return "无"
        return " | ".join(unique_lines[:2])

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

    def _question_looks_like_amount_request(self, question: str) -> bool:
        keywords = ["账面价值", "本期增加", "本期减少", "本年增加", "本年减少", "金额", "余额", "多少", "合计"]
        return any(keyword in question for keyword in keywords)

    def _looks_like_title_question(self, question: str) -> bool:
        return "标题" in question or "项目标题" in question

    def _looks_like_explanation_question(self, question: str) -> bool:
        return any(keyword in question for keyword in ["时间维度", "按什么", "如何分析", "怎么分析"])

    def _count_numeric_tokens(self, content: str) -> int:
        return len(re.findall(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", content))

    def _strip_question_suffix(self, text: str) -> str:
        stripped = text.strip()
        for suffix in ["是多少", "为多少", "有多少", "是什么", "多少"]:
            if stripped.endswith(suffix):
                return stripped[: -len(suffix)].strip(" ：:")
        return stripped
