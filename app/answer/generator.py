import re


class AnswerGenerator:
    """轻量回答生成器。"""

    table_prefix = "表格内容："

    def generate(self, question: str, citations: list[dict], guardrail: dict) -> dict:
        """基于检索结果组装答案。"""
        refusal_reason = guardrail.get("refusal_reason")
        if refusal_reason:
            fallback_quote = citations[0]["content"][:180] if citations else ""
            answer = "未在文档中找到充分依据，当前不建议直接作答。"
            if fallback_quote:
                answer += f" 最接近的证据片段是：{fallback_quote}"
            return {
                "answer": answer,
                "confidence": guardrail["confidence"],
                "needs_human_check": guardrail["needs_human_check"],
                "refusal_reason": refusal_reason,
            }

        direct_answer = self._build_direct_answer(question, citations)
        if direct_answer:
            return {
                "answer": direct_answer,
                "confidence": guardrail["confidence"],
                "needs_human_check": guardrail["needs_human_check"],
                "refusal_reason": None,
            }

        snippets = []
        for citation in citations[:3]:
            snippet = citation["content"].strip().replace("\n", " ")
            if len(snippet) > 120:
                snippet = f"{snippet[:120]}..."
            snippets.append(f"第 {citation['page_no']} 页提到：{snippet}")

        answer = "根据文档内容，" + "；".join(snippets)
        return {
            "answer": answer,
            "confidence": guardrail["confidence"],
            "needs_human_check": guardrail["needs_human_check"],
            "refusal_reason": None,
        }

    def _build_direct_answer(self, question: str, citations: list[dict]) -> str | None:
        """优先生成更短、更像答案的回复。"""
        top_hit = citations[0] if citations else None
        if not top_hit:
            return None

        if self._is_period_question(question):
            for citation in citations:
                period = self._extract_period(citation["content"])
                if period:
                    return f"根据第 {citation['page_no']} 页内容，这份报表对应期间是：{period}。"

        if self._is_title_question(question):
            for citation in citations:
                title = self._extract_title(citation["content"])
                if title:
                    return f"根据第 {citation['page_no']} 页内容，相关项目标题是：{title}。"

        if self._looks_like_amount_question(question):
            exact_amount_answer = self._build_amount_answer_from_citations(question, citations)
            if exact_amount_answer:
                return exact_amount_answer

        table_candidates = [
            citation
            for citation in citations
            if bool(citation.get("is_table")) or self.table_prefix in citation["content"]
        ]
        for citation in table_candidates:
            table_answer = self._build_table_answer(question, citation)
            if table_answer:
                return table_answer

        for citation in citations:
            amount_answer = self._extract_amount_answer(question, citation)
            if amount_answer:
                return amount_answer

        return None

    def _build_amount_answer_from_citations(self, question: str, citations: list[dict]) -> str | None:
        exact_terms = self._extract_exact_amount_terms(question)
        for exact_term in exact_terms:
            exact_answer = self._find_exact_amount_answer(exact_term, citations)
            if exact_answer:
                return exact_answer

        focus_terms = self._extract_table_focus_terms(question)
        best_candidate: tuple[int, int, int, int, int, dict, str, list[str]] | None = None

        for citation_index, citation in enumerate(citations):
            for line in self._extract_candidate_lines(citation["content"]):
                values = self._extract_numeric_values(line)
                if not values:
                    continue

                match_lengths = [len(term) for term in focus_terms if term and term in line]
                if not match_lengths:
                    continue

                numeric_count = len(values)
                excess_numeric_penalty = -max(0, numeric_count - 12)
                score = (max(match_lengths), sum(match_lengths), excess_numeric_penalty, -len(line), -citation_index)
                payload = (score[0], score[1], score[2], score[3], score[4], citation, line, values)
                if best_candidate is None or payload[:5] > best_candidate[:5]:
                    best_candidate = payload

        if best_candidate is None:
            return None

        _, _, _, _, _, citation, line, values = best_candidate
        label = self._extract_line_label(line)
        return f"根据第 {citation['page_no']} 页内容，{label}对应的数值为：{values[-1]}。"

    def _find_exact_amount_answer(self, exact_term: str, citations: list[dict]) -> str | None:
        best_candidate: tuple[int, int, int, int, dict, list[str]] | None = None

        for citation in citations:
            for line in self._extract_candidate_lines(citation["content"]):
                if exact_term not in line:
                    continue
                values = self._extract_numeric_values(line)
                if not values:
                    continue
                starts_with_term = 1 if line.strip().startswith(exact_term) else 0
                excess_numeric_penalty = -max(0, len(values) - 12)
                payload = (
                    starts_with_term,
                    excess_numeric_penalty,
                    -len(line),
                    -citation["page_no"],
                    citation,
                    values,
                )
                if best_candidate is None or payload[:4] > best_candidate[:4]:
                    best_candidate = payload

        if best_candidate is None:
            return None

        _, _, _, _, citation, values = best_candidate
        return f"根据第 {citation['page_no']} 页内容，{exact_term}对应的数值为：{values[-1]}。"

    def _build_table_answer(self, question: str, citation: dict) -> str | None:
        """从表格块里提取更直接的问答结果。"""
        target_line = self._find_best_table_line(question, citation["content"])
        if not target_line:
            return None

        values = self._extract_numeric_values(target_line)
        if not values and self._looks_like_amount_question(question):
            numeric_lines = self._find_numeric_table_lines(citation["content"])
            best_numeric_line = self._choose_best_numeric_line(question, numeric_lines)
            if best_numeric_line:
                target_line = best_numeric_line
                values = self._extract_numeric_values(target_line)

        if not values:
            return f"根据第 {citation['page_no']} 页表格内容，相关条目是：{target_line}。"

        if self._looks_like_amount_question(question):
            label = target_line.split("|")[0].strip() if "|" in target_line else self._extract_line_label(target_line)
            return f"根据第 {citation['page_no']} 页表格内容，{label}对应的数值为：{values[-1]}。"

        return f"根据第 {citation['page_no']} 页表格内容，相关条目是：{target_line}。"

    def _find_best_table_line(self, question: str, content: str) -> str | None:
        """找出最可能回答问题的表格行。"""
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if lines and lines[0] == self.table_prefix:
            lines = lines[1:]

        question_tokens = self._tokenize(question)
        focus_terms = self._extract_table_focus_terms(question)
        focus_candidates = [
            line
            for line in lines
            if any(term in line for term in focus_terms if term and len(term) <= 20)
        ]
        if focus_candidates:
            numeric_focus_candidates = [line for line in focus_candidates if self._extract_numeric_values(line)]
            lines = numeric_focus_candidates or focus_candidates

        best_line = None
        best_score = -1
        for line in lines:
            line_tokens = self._tokenize(line)
            overlap = len(set(question_tokens) & set(line_tokens))
            numeric_bonus = 3 if self._extract_numeric_values(line) else 0
            focus_bonus = 0
            for term in focus_terms:
                normalized_term = term.replace("合计", "").replace("是多少", "").replace("多少", "").strip()
                if normalized_term and normalized_term in line:
                    focus_bonus += 12
            structural_bonus = 4 if "|" in line else 0
            score = overlap * 8 + numeric_bonus + focus_bonus + structural_bonus
            if score > best_score:
                best_score = score
                best_line = line

        if best_line and best_score > 0:
            return best_line
        return lines[0] if lines else None

    def _find_numeric_table_lines(self, content: str) -> list[str]:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if lines and lines[0] == self.table_prefix:
            lines = lines[1:]
        return [line for line in lines if len(self._extract_numeric_values(line)) >= 1]

    def _choose_best_numeric_line(self, question: str, lines: list[str]) -> str | None:
        if not lines:
            return None

        focus_terms = self._extract_table_focus_terms(question)
        scored_lines = []
        question_tokens = self._tokenize(question)
        for line in lines:
            overlap = len(set(question_tokens) & set(self._tokenize(line)))
            focus_bonus = sum(8 for term in focus_terms if term and term in line)
            numeric_count = len(self._extract_numeric_values(line))
            scored_lines.append((overlap + focus_bonus + numeric_count, line))
        scored_lines.sort(key=lambda item: item[0], reverse=True)
        return scored_lines[0][1]

    def _extract_amount_answer(self, question: str, citation: dict) -> str | None:
        """从普通文本中抽取金额或结果值。"""
        if not self._looks_like_amount_question(question):
            return None

        lines = [line.strip() for line in citation["content"].splitlines() if line.strip()]
        focus_terms = self._extract_table_focus_terms(question)
        for line in lines:
            if not any(term in line for term in focus_terms):
                continue
            values = self._extract_numeric_values(line)
            if values:
                label = self._extract_line_label(line)
                return f"根据第 {citation['page_no']} 页内容，{label}对应的数值为：{values[-1]}。"

        values = self._extract_numeric_values(citation["content"])
        if values:
            return f"根据第 {citation['page_no']} 页内容，相关数值为：{values[-1]}。"
        return None

    def _extract_period(self, content: str) -> str | None:
        period_patterns = [
            r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*至\s*(?:\d{4}\s*年\s*)?\d{1,2}\s*月\s*\d{1,2}\s*日\s*止期间",
            r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日\s*至\s*(?:\d{4}\s*年\s*)?\d{1,2}\s*月\s*\d{1,2}\s*日",
        ]
        for pattern in period_patterns:
            matches = re.findall(pattern, content)
            if matches:
                return self._normalize_period_text(matches[0])
        return None

    def _extract_title(self, content: str) -> str | None:
        compact = re.sub(r"\s+", "", content)
        anchored_match = re.search(r"第\d+页(\d+[\u4e00-\u9fff]{2,20})", compact)
        if anchored_match:
            raw_candidate = anchored_match.group(1).strip()
            candidate = re.sub(r"^(\d+)", r"\1 ", raw_candidate, count=1)
            if len(candidate) <= 30:
                return candidate

        lines = [re.sub(r"\s+", " ", line).strip() for line in content.splitlines() if line.strip()]
        for line in lines:
            compact = line.replace(" ", "")
            if re.fullmatch(r"第\d+页", compact):
                continue
            if "|" in line:
                continue
            if len(self._extract_numeric_values(line)) >= 3:
                continue
            match = re.match(r"^(\d+\s+[^\d\s][^|]{1,30})$", line)
            if not match:
                continue
            candidate = match.group(1).strip()
            if len(candidate) <= 30:
                return candidate
        return None

    def _extract_numeric_values(self, text: str) -> list[str]:
        return re.findall(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", text)

    def _normalize_period_text(self, text: str) -> str:
        return re.sub(r"\s+", "", text)

    def _extract_table_focus_terms(self, question: str) -> list[str]:
        focus_terms: list[str] = []
        normalized = (
            question.replace("？", "")
            .replace("?", "")
            .replace("。", "")
            .replace("，", "")
            .strip()
        )

        after_in_match = re.search(r"中(.+)", normalized)
        if after_in_match:
            candidate = after_in_match.group(1).strip()
            candidate = re.sub(r"(是多少|为多少|是什么|多少)$", "", candidate).strip()
            candidate = candidate.replace("合计", "").strip()
            if candidate:
                focus_terms.append(candidate)

        phrase_matches = re.findall(r"([^\s]+?(?:合同金额|合约金额|金融负债|金额|余额|合计))", normalized)
        for phrase in phrase_matches:
            cleaned = re.sub(r"(是多少|为多少|是什么|多少)$", "", phrase).strip()
            cleaned = cleaned.replace("合计", "").strip()
            if cleaned:
                focus_terms.append(cleaned)

        stripped = re.sub(r"(是多少|为多少|是什么|多少)$", "", normalized).strip()
        if stripped and not focus_terms:
            focus_terms.append(stripped)

        unique_terms: list[str] = []
        for term in focus_terms:
            if term and term not in unique_terms:
                unique_terms.append(term)
        return sorted(unique_terms, key=len, reverse=True)

    def _extract_candidate_lines(self, content: str) -> list[str]:
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if lines and lines[0] == self.table_prefix:
            lines = lines[1:]
        return lines

    def _extract_exact_amount_terms(self, question: str) -> list[str]:
        exact_terms = []
        for term in ("应付合约金额", "应付合同金额", "金融负债合计"):
            if term in question:
                exact_terms.append(term)
        return exact_terms

    def _extract_line_label(self, line: str) -> str:
        if "|" in line:
            return line.split("|")[0].strip()

        match = re.match(r"^([^\d(（-][^\d]{0,30})", line.strip())
        if match:
            return match.group(1).strip()
        return "相关条目"

    def _tokenize(self, text: str) -> list[str]:
        lowered = text.lower()
        cjk_chars = [char for char in lowered if "\u4e00" <= char <= "\u9fff"]
        words = re.findall(r"[a-z0-9_]+", lowered)
        bigrams = [f"{cjk_chars[index]}{cjk_chars[index + 1]}" for index in range(len(cjk_chars) - 1)]
        return cjk_chars + bigrams + words

    def _is_period_question(self, question: str) -> bool:
        return "期间" in question or "报告期" in question

    def _is_title_question(self, question: str) -> bool:
        return "标题" in question or "项目标题" in question

    def _looks_like_amount_question(self, question: str) -> bool:
        return any(keyword in question for keyword in ["合计", "余额", "金额", "多少", "数值", "合同", "合约"])
