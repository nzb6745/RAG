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


class ImportStepStatus(BaseModel):
    """导入任务单个阶段状态。"""

    key: str
    label: str
    status: str
    message: str
    updated_at: str


class ImportTaskAcceptedResponse(BaseModel):
    """异步导入任务创建返回。"""

    task_id: str
    document_id: str
    file_name: str
    status: str
    current_step: str
    status_path: str


class ImportTaskStatusResponse(BaseModel):
    """异步导入任务状态返回。"""

    task_id: str
    document_id: str
    file_name: str
    status: str
    current_step: str
    created_at: str
    updated_at: str
    error_message: str | None = None
    steps: list[ImportStepStatus]
    result: ImportResponse | None = None
