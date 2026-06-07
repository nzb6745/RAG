from pathlib import Path

from app.core.settings import get_settings
from app.ingest.mineru_parser import MinerUParser
from app.ingest.models import ParsedDocument
from app.ingest.pypdf_fallback import PyPdfFallbackParser


class PdfParser:
    """PDF 解析协调器。"""

    def __init__(self) -> None:
        self.mineru_parser = MinerUParser()
        self.fallback_parser = PyPdfFallbackParser()

    def parse(self, document_id: str, pdf_path: Path, output_dir: Path) -> ParsedDocument:
        """优先走 MinerU，失败后明确回退到 PyPDF。"""
        settings = get_settings()
        if settings.use_mineru:
            try:
                return self.mineru_parser.parse(document_id, pdf_path, output_dir)
            except RuntimeError as exc:
                fallback_reason = str(exc)
        else:
            fallback_reason = "配置关闭 MinerU，使用 PyPDF fallback。"

        return self.fallback_parser.parse(
            document_id,
            pdf_path,
            requested_primary_parser="mineru",
            fallback_reason=fallback_reason,
        )
