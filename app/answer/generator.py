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
            evidence_lines.append(
                "\n".join(
                    [
                        f"[证据{index}]",
                        f"页码: {citation.get('page_no', 0)}",
                        f"块类型: {citation.get('block_type', '') or 'unknown'}",
                        f"是否表格: {'是' if citation.get('is_table') else '否'}",
                        f"检索分数: {citation.get('score', 0.0)}",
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
