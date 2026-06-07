from pydantic import BaseModel


class ImportResponse(BaseModel):
    """导入接口返回结构。"""

    document_id: str
    file_name: str
    pdf_type: str
    parser_name: str
    parse_strategy: str
    chunk_count: int
    vector_backend: str
    parsed_md_path: str
    parsed_json_path: str
    chunks_path: str
