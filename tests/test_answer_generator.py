from app.answer.generator import AnswerGenerator


class StubLlmClient:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.answer


def test_answer_generator_returns_llm_answer_and_guardrail_fields():
    llm_client = StubLlmClient("The answer comes from the cited evidence.")
    generator = AnswerGenerator(llm_client=llm_client)
    citations = [
        {
            "page_no": 4,
            "content": "Report period: January to June 2025.",
            "is_table": False,
            "score": 0.93,
        }
    ]
    guardrail = {
        "confidence": 0.95,
        "needs_human_check": False,
        "refusal_reason": None,
    }

    result = generator.generate("What period does this report cover?", citations, guardrail)

    assert result == {
        "answer": "The answer comes from the cited evidence.",
        "confidence": 0.95,
        "needs_human_check": False,
        "refusal_reason": None,
    }
    assert len(llm_client.prompts) == 1
    assert "What period does this report cover?" in llm_client.prompts[0]
    assert "Report period: January to June 2025." in llm_client.prompts[0]
    assert "0.93" in llm_client.prompts[0]


def test_answer_generator_includes_refusal_reason_in_prompt():
    llm_client = StubLlmClient("Insufficient evidence. I must refuse to answer.")
    generator = AnswerGenerator(llm_client=llm_client)
    guardrail = {
        "confidence": 0.22,
        "needs_human_check": True,
        "refusal_reason": "evidence is insufficient",
    }

    result = generator.generate("What is the exact amount?", [], guardrail)

    assert result == {
        "answer": "Insufficient evidence. I must refuse to answer.",
        "confidence": 0.22,
        "needs_human_check": True,
        "refusal_reason": "evidence is insufficient",
    }
    assert len(llm_client.prompts) == 1
    assert "evidence is insufficient" in llm_client.prompts[0]
    assert "What is the exact amount?" in llm_client.prompts[0]
