from pathlib import Path

from pypdf import PdfReader

from app.ingest.models import ParsedDocument
from app.ingest.parser_utils import detect_pdf_type_from_pages, split_markdown_pages


class PyPdfFallbackParser:
    """PyPDF 降级解析器。"""

    parser_name = "pypdf_fallback"

    def parse(
        self,
        document_id: str,
        pdf_path: Path,
        *,
        requested_primary_parser: str,
        fallback_reason: str,
    ) -> ParsedDocument:
        """使用 PyPDF 提取文本，并明确标注这是 fallback 路径。"""
        reader = PdfReader(str(pdf_path))
        markdown_parts: list[str] = []

        for index, page in enumerate(reader.pages, start=1):
            raw_text = (page.extract_text() or "").strip()
            page_text = raw_text or f"第 {index} 页未提取到文本，可能是扫描件，建议启用 OCR。"
            markdown_parts.append(f"# 第 {index} 页\n\n{page_text}")

        markdown = "\n\n".join(markdown_parts).strip()
        pages = split_markdown_pages(markdown)
        pdf_type, pdf_type_metadata = detect_pdf_type_from_pages(pages)

        return ParsedDocument(
            document_id=document_id,
            source_file=pdf_path.name,
            pdf_type=pdf_type,
            parser_name=self.parser_name,
            markdown=markdown,
            pages=pages,
            parse_metadata={
                "requested_primary_parser": requested_primary_parser,
                "effective_parser": self.parser_name,
                "parse_strategy": "pypdf_text_fallback",
                "fallback_used": True,
                "fallback_reason": fallback_reason,
                "pdf_type_detection": pdf_type_metadata,
            },
        )
