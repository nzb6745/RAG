from app.ingest.chunker import Chunker
from app.ingest.models import ParsedBlock, ParsedDocument, ParsedPage


def test_chunker_keeps_page_metadata(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-1",
        source_file="demo.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="# 第 1 页\n\n这是第一页内容。",
        pages=[
            ParsedPage(
                page_no=1,
                text="这是第一页内容。\n\n这里还有第二段。",
                blocks=[
                    ParsedBlock(
                        block_id="p1-b1",
                        page_no=1,
                        block_type="text",
                        text="这是第一页内容。",
                        section_title="第 1 页",
                    ),
                    ParsedBlock(
                        block_id="p1-b2",
                        page_no=1,
                        block_type="text",
                        text="这里还有第二段。",
                        section_title="第 1 页",
                    ),
                ],
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)

    assert len(chunks) >= 1
    assert chunks[0]["page_no"] == 1
    assert chunks[0]["source_file"] == "demo.pdf"
    assert chunks[0]["parser_name"] == "mineru"
    assert "content" in chunks[0]


def test_chunker_marks_markdown_table_blocks(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-table-markdown",
        source_file="table.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=1,
                text="| 项目 | 数值 |\n| --- | --- |\n| 电压 | 220V |\n| 电流 | 10A |",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)

    assert len(chunks) == 1
    assert chunks[0]["is_table"] is True
    assert chunks[0]["content"].startswith("表格内容：")
    assert "项目 | 数值" in chunks[0]["content"]


def test_chunker_marks_space_aligned_table_blocks(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-table-space",
        source_file="table.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=1,
                text="项目  参数  数值\n电压  输入  220V\n电流  额定  10A",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)

    assert len(chunks) == 1
    assert chunks[0]["is_table"] is True
    assert "电压 | 输入 | 220V" in chunks[0]["content"]


def test_chunker_does_not_misclassify_normal_paragraph(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-plain",
        source_file="plain.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=1,
                text="本章主要介绍设备安装流程。安装前需要检查电源、电缆和接地情况。\n\n如果发现异常，应立即停止操作。",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)

    assert chunks[0]["is_table"] is False
    assert not chunks[0]["content"].startswith("表格内容：")
