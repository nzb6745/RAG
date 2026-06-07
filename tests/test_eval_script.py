import json
from pathlib import Path

from scripts.run_eval import _copy_to_upload_dir


def test_eval_questions_file_exists():
    questions_path = Path("data/eval/sample_assignment_questions.json")
    assert questions_path.exists()

    questions = json.loads(questions_path.read_text(encoding="utf-8"))
    assert len(questions) == 5
    assert any(item["is_table_question"] for item in questions)
    assert any(item["expected_refusal"] for item in questions)


def test_copy_to_upload_dir(tmp_path):
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"pdf")

    target = _copy_to_upload_dir(source, "eval-test-doc")

    assert target.exists()
    assert target.name == "sample.pdf"
