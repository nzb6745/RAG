import json
from pathlib import Path

from scripts.run_eval import _build_thresholds, _copy_to_upload_dir, _normalize_question_item


def test_eval_questions_file_exists():
    questions_path = Path("data/eval/sample_assignment_questions.json")
    assert questions_path.exists()

    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    assert len(questions) >= 7
    assert any(item["是否表格题"] for item in questions)
    assert any(item["期望拒答"] for item in questions)
    assert any("证据一致性" in item.get("评估分组", []) for item in questions)
    assert any("Sunrise Capital Holdings V Limited" in item["问题"] for item in questions)
    assert any("西藏信昇股权投资合伙企业" in item["问题"] for item in questions)
    assert any("Alfalah CLSA Securities (Private) Limited" in item["问题"] for item in questions)


def test_normalize_question_item_supports_chinese_schema():
    item = {
        "题目编号": "q-demo",
        "问题": "金融负债合计是多少？",
        "期望答案包含": ["1,425,380,340,259.77"],
        "期望页码": 5,
        "期望拒答": False,
        "是否表格题": True,
        "评估分组": ["表格金额抽取"],
        "期望主证据包含": ["金融负债合计", "合计：1,425,380,340,259.77"],
        "期望主证据块类型": ["table_row"],
    }

    normalized = _normalize_question_item(item)

    assert normalized["题目编号"] == "q-demo"
    assert normalized["问题"] == "金融负债合计是多少？"
    assert normalized["期望答案包含"] == ["1,425,380,340,259.77"]
    assert normalized["期望页码"] == 5
    assert normalized["期望拒答"] is False
    assert normalized["是否表格题"] is True
    assert "表格金额抽取" in normalized["评估分组"]
    assert "证据一致性" in normalized["评估分组"]
    assert normalized["期望主证据块类型"] == ["table_row"]


def test_build_thresholds_returns_chinese_threshold_keys():
    questions = [
        _normalize_question_item(
            {
                "题目编号": "q1",
                "问题": "问题1",
                "期望答案包含": ["A"],
                "期望页码": 1,
                "期望拒答": False,
                "是否表格题": False,
            }
        ),
        _normalize_question_item(
            {
                "题目编号": "q2",
                "问题": "问题2",
                "期望答案包含": [],
                "期望页码": None,
                "期望拒答": True,
                "是否表格题": False,
            }
        ),
    ]

    class Args:
        min_page_hit = None
        min_answer_hit = None
        min_question_pass = None
        require_milvus = True

    thresholds = _build_thresholds(questions, Args())

    assert thresholds["要求Milvus主链"] is True
    assert "最低页码命中题数" in thresholds
    assert "最低答案命中题数" in thresholds
    assert "最低逐题通过数" in thresholds


def test_copy_to_upload_dir(tmp_path):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"pdf")

    target = _copy_to_upload_dir(source, "eval-test-doc")

    assert target.exists()
    assert target.name == "sample.pdf"
