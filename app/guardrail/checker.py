class GuardrailChecker:
    """问答自检器。"""

    placeholder_markers = (
        "未提取到文本",
        "建议启用 OCR",
        "未提取到正文",
        "该文档未提取到正文",
    )
    disclosure_keywords = ("员工", "人数", "披露", "联系方式", "地址", "电话", "邮箱")

    def evaluate(self, question: str, citations: list[dict]) -> dict:
        """根据证据数量、分数和词项锚点做简单判断。"""
        if not citations:
            return {
                "confidence": 0.0,
                "needs_human_check": True,
                "refusal_reason": "未在文档中找到可用证据。",
            }

        top_score = citations[0].get("score", 0.0)
        if self._is_placeholder_only(citations):
            return {
                "confidence": round(min(0.15, top_score), 4),
                "needs_human_check": True,
                "refusal_reason": "当前仅命中占位或解析失败文本，建议拒答。",
            }

        if top_score < 0.2:
            return {
                "confidence": round(top_score, 4),
                "needs_human_check": True,
                "refusal_reason": "检索到的证据相关性较弱，建议拒答。",
            }

        if len(question.strip()) <= 2:
            return {
                "confidence": round(min(0.4, top_score), 4),
                "needs_human_check": True,
                "refusal_reason": "问题过短，可能缺少上下文。",
            }

        if self._looks_like_missing_disclosure(question) and not self._citations_cover_disclosure_anchor(question, citations):
            return {
                "confidence": round(min(0.35, top_score), 4),
                "needs_human_check": True,
                "refusal_reason": "命中了弱相关证据，但没有找到问题里的关键披露项，建议拒答。",
            }

        confidence = min(0.95, round(0.45 + top_score / 2, 4))
        return {
            "confidence": confidence,
            "needs_human_check": confidence < 0.65,
            "refusal_reason": None,
        }

    def _is_placeholder_only(self, citations: list[dict]) -> bool:
        useful_hits = [
            citation
            for citation in citations
            if not any(marker in citation.get("content", "") for marker in self.placeholder_markers)
        ]
        return not useful_hits

    def _looks_like_missing_disclosure(self, question: str) -> bool:
        return any(keyword in question for keyword in self.disclosure_keywords)

    def _citations_cover_disclosure_anchor(self, question: str, citations: list[dict]) -> bool:
        citation_text = "\n".join(citation.get("content", "") for citation in citations)
        anchor_terms = [keyword for keyword in self.disclosure_keywords if keyword in question]
        if not anchor_terms:
            return True
        return any(term in citation_text for term in anchor_terms)
