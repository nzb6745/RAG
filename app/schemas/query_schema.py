from pydantic import BaseModel, Field


class Citation(BaseModel):
    """引用片段。"""

    chunk_id: str
    page_no: int
    score: float
    source_file: str
    quote: str
    is_table: bool = False
    block_type: str = ""
    is_primary: bool = False


class QueryRequest(BaseModel):
    """问答请求。"""

    document_id: str = Field(..., description="导入后返回的文档标识")
    question: str = Field(..., min_length=1, description="用户问题")
    top_k: int | None = Field(default=None, ge=1, le=10)


class QueryResponse(BaseModel):
    """问答响应。"""

    document_id: str
    question: str
    answer: str
    citations: list[Citation]
    primary_citation: Citation | None = None
    confidence: float
    needs_human_check: bool
    refusal_reason: str | None = None
    retrieval_backend: str
    reranker_name: str
