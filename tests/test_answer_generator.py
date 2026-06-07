from app.answer.generator import AnswerGenerator


def test_answer_generator_normalizes_period_answer():
    generator = AnswerGenerator()
    citations = [
        {
            "page_no": 4,
            "content": "中信证券股份有限公司\n2025年1月1日至 6月30日止期间 财务报表",
            "is_table": False,
        }
    ]
    guardrail = {"confidence": 0.95, "needs_human_check": False, "refusal_reason": None}

    result = generator.generate("这份报表对应什么期间？", citations, guardrail)

    assert "2025年1月1日至6月30日止期间" in result["answer"]


def test_answer_generator_prefers_numeric_table_row():
    generator = AnswerGenerator()
    citations = [
        {
            "page_no": 5,
            "content": "表格内容：\n以总额交割的衍生金融负债\n应收合约金额 | - (167,900,781,712.12) | (163,578,881,841.55)\n应付合约金额 | - 169,137,437,637.57 | 164,975,209,120.49 | 26,276,507,823.21 | 8,076,965,044.85 | - 368,466,119,626.12",
            "is_table": True,
        }
    ]
    guardrail = {"confidence": 0.95, "needs_human_check": False, "refusal_reason": None}

    result = generator.generate("以总额交割的衍生金融负债中，应付合约金额合计是多少？", citations, guardrail)

    assert "368,466,119,626.12" in result["answer"]
