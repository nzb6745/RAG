from dataclasses import asdict, dataclass, field


@dataclass
class ParsedBlock:
    """结构化解析块。"""

    block_id: str
    page_no: int
    block_type: str
    text: str
    section_title: str
    is_table: bool = False
    rows: list[str] = field(default_factory=list)


@dataclass
class ParsedPage:
    """单页解析结果。"""

    page_no: int
    text: str
    blocks: list[ParsedBlock] = field(default_factory=list)


@dataclass
class ParsedDocument:
    """文档解析结果。"""

    document_id: str
    source_file: str
    pdf_type: str
    parser_name: str
    markdown: str
    pages: list[ParsedPage]
    parse_metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """转换为可序列化字典。"""
        return {
            "document_id": self.document_id,
            "source_file": self.source_file,
            "pdf_type": self.pdf_type,
            "parser_name": self.parser_name,
            "markdown": self.markdown,
            "pages": [
                {
                    "page_no": page.page_no,
                    "text": page.text,
                    "blocks": [asdict(block) for block in page.blocks],
                }
                for page in self.pages
            ],
            "parse_metadata": self.parse_metadata,
        }
