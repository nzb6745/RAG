from app.retrieve.local_store import LocalVectorStore
from app.schemas.query_schema import QueryRequest
from app.services.query_service import QueryService


class StubLlmClient:
    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.answer


def test_query_service_refuses_when_no_hit():
    service = QueryService()
    service.generator.llm_client = StubLlmClient("证据不足，当前拒答。")

    response = service.ask(QueryRequest(document_id="missing-doc", question="不存在的问题"))

    assert response.needs_human_check is True
    assert response.refusal_reason is not None
    assert response.answer == "证据不足，当前拒答。"


def test_query_service_returns_citation():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-2",
        [
            {
                "chunk_id": "chunk-1",
                "document_id": "doc-2",
                "content": "万用表使用前需要检查量程和表笔连接。",
                "page_no": 2,
                "source_file": "demo.pdf",
                "section_title": "第2页",
                "is_table": False,
            }
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("根据第2页内容，使用前需要检查量程和表笔连接。")

    response = service.ask(QueryRequest(document_id="doc-2", question="万用表使用前要检查什么？"))

    assert response.citations
    assert response.citations[0].page_no == 2
    assert "检查量程和表笔连接" in response.answer
    assert response.retrieval_backend == "local"
    assert response.reranker_name == "rule_based_reranker"


def test_query_service_prefers_table_answer():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-table",
        [
            {
                "chunk_id": "chunk-table",
                "document_id": "doc-table",
                "content": "表格内容：\n金融负债合计| 702,404,052,502.15 | 1,425,380,340,259.77",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "第5页",
                "is_table": True,
            }
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("依据表格内容，金融负债合计为 1,425,380,340,259.77。")

    response = service.ask(QueryRequest(document_id="doc-table", question="金融负债合计是多少？"))

    assert response.refusal_reason is None
    assert "1,425,380,340,259.77" in response.answer
    assert response.citations[0].is_table is True


def test_query_service_downranks_placeholder_chunk():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-placeholder",
        [
            {
                "chunk_id": "chunk-placeholder",
                "document_id": "doc-placeholder",
                "content": "第6页未提取到文本，可能是扫描件，建议启用 OCR。",
                "page_no": 6,
                "source_file": "demo.pdf",
                "section_title": "第6页",
                "is_table": False,
            },
            {
                "chunk_id": "chunk-real",
                "document_id": "doc-placeholder",
                "content": "第90页 41 其他综合收益。",
                "page_no": 3,
                "source_file": "demo.pdf",
                "section_title": "第3页",
                "is_table": False,
            },
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("第90页的项目标题是 41 其他综合收益。")

    response = service.ask(QueryRequest(document_id="doc-placeholder", question="第90页的项目标题是什么？"))

    assert response.citations
    assert response.citations[0].page_no == 3
    assert "41 其他综合收益" in response.answer
