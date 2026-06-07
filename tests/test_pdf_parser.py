from pathlib import Path

from app.ingest.models import ParsedDocument, ParsedPage
from app.ingest.pdf_parser import PdfParser
from app.ingest.parser_utils import detect_pdf_type_from_pages


def test_pdf_parser_detects_text_pdf():
    pages = [
        ParsedPage(page_no=1, text="这是一个文本型 PDF 页面，包含比较完整的说明文字和操作步骤。"),
        ParsedPage(page_no=2, text="第二页继续说明参数设置、接线方式和注意事项，文本长度也足够。"),
    ]

    pdf_type, metadata = detect_pdf_type_from_pages(pages)

    assert pdf_type == "text"
    assert metadata["effective_pages"] == 2
    assert metadata["effective_page_ratio"] == 1.0


def test_pdf_parser_detects_scan_like_pdf():
    pages = [
        ParsedPage(page_no=1, text="第 1 页未提取到文本，可能是扫描件，建议启用 OCR。"),
        ParsedPage(page_no=2, text=""),
        ParsedPage(page_no=3, text="## @@"),
    ]

    pdf_type, metadata = detect_pdf_type_from_pages(pages)

    assert pdf_type == "scan_like"
    assert metadata["effective_pages"] == 0
    assert "疑似扫描件" in metadata["reason"]


def test_pdf_parser_prefers_mineru_when_available(monkeypatch, tmp_path):
    parser = PdfParser()
    expected = ParsedDocument(
        document_id="doc-1",
        source_file="demo.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="# 第 1 页\n\n正文",
        pages=[ParsedPage(page_no=1, text="正文")],
        parse_metadata={"parse_strategy": "mineru_markdown"},
    )

    def fake_parse(document_id: str, pdf_path: Path, output_dir: Path) -> ParsedDocument:
        return expected

    monkeypatch.setattr(parser.mineru_parser, "parse", fake_parse)
    result = parser.parse("doc-1", tmp_path / "demo.pdf", tmp_path)

    assert result is expected


def test_pdf_parser_marks_pypdf_as_explicit_fallback(monkeypatch, tmp_path):
    parser = PdfParser()

    def raise_error(document_id: str, pdf_path: Path, output_dir: Path) -> ParsedDocument:
        raise RuntimeError("未找到 mineru 命令。")

    fallback_result = ParsedDocument(
        document_id="doc-2",
        source_file="demo.pdf",
        pdf_type="scan_like",
        parser_name="pypdf_fallback",
        markdown="# 第 1 页\n\n占位文本",
        pages=[ParsedPage(page_no=1, text="占位文本")],
        parse_metadata={
            "requested_primary_parser": "mineru",
            "effective_parser": "pypdf_fallback",
            "fallback_used": True,
            "fallback_reason": "未找到 mineru 命令。",
        },
    )

    def fake_fallback_parse(
        document_id: str,
        pdf_path: Path,
        *,
        requested_primary_parser: str,
        fallback_reason: str,
    ) -> ParsedDocument:
        assert requested_primary_parser == "mineru"
        assert fallback_reason == "未找到 mineru 命令。"
        return fallback_result

    monkeypatch.setattr(parser.mineru_parser, "parse", raise_error)
    monkeypatch.setattr(parser.fallback_parser, "parse", fake_fallback_parse)

    result = parser.parse("doc-2", tmp_path / "demo.pdf", tmp_path)

    assert result is fallback_result
    assert result.parse_metadata["fallback_used"] is True
