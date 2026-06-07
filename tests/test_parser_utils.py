from app.ingest.parser_utils import build_blocks_from_page, normalize_page_text


def test_build_blocks_from_page_extracts_html_table():
    page_text = """说明文字\n\n<table><tr><td>项目</td><td>金额</td></tr><tr><td>金融负债合计</td><td>1,425,380,340,259.77</td></tr></table>\n\n补充说明"""

    blocks = build_blocks_from_page(5, page_text)

    assert len(blocks) == 3
    assert blocks[1].is_table is True
    assert blocks[1].text.startswith("表格内容：")
    assert "金融负债合计 | 1,425,380,340,259.77" in blocks[1].text


def test_build_blocks_from_page_skips_markdown_image_only_block():
    page_text = "![](images/example.jpg)\n\n这里是正文"

    blocks = build_blocks_from_page(2, page_text)

    assert len(blocks) == 1
    assert blocks[0].text == "这里是正文"


def test_normalize_page_text_removes_html_and_image_noise():
    page_text = "![](images/example.jpg)\n<table><tr><td>项目</td><td>金额</td></tr></table>"

    normalized = normalize_page_text(page_text)

    assert "images/example.jpg" not in normalized
    assert "<table>" not in normalized
    assert "项目" in normalized
