from app.retrieve.local_store import LocalVectorStore
from app.schemas.query_schema import QueryRequest
from app.services.query_service import QueryService


def test_query_service_refuses_when_no_hit():
    service = QueryService()
    response = service.ask(QueryRequest(document_id="missing-doc", question="不存在的问题"))

    assert response.needs_human_check is True
    assert response.refusal_reason is not None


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
                "section_title": "第 2 页",
                "is_table": False,
            }
        ],
    )
    service = QueryService()
    response = service.ask(QueryRequest(document_id="doc-2", question="万用表使用前要检查什么？"))

    assert response.citations
    assert response.citations[0].page_no == 2
    assert "第 2 页" in response.answer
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
                "content": "表格内容：\n金融负债合计 | 702,404,052,502.15 | 1,425,380,340,259.77",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "第 5 页",
                "is_table": True,
            }
        ],
    )
    service = QueryService()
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
                "content": "第 6 页未提取到文本，可能是扫描件，建议启用 OCR。",
                "page_no": 6,
                "source_file": "demo.pdf",
                "section_title": "第 6 页",
                "is_table": False,
            },
            {
                "chunk_id": "chunk-real",
                "document_id": "doc-placeholder",
                "content": "第 90 页 41 其他综合收益。",
                "page_no": 3,
                "source_file": "demo.pdf",
                "section_title": "第 3 页",
                "is_table": False,
            },
        ],
    )
    service = QueryService()
    response = service.ask(QueryRequest(document_id="doc-placeholder", question="第90页的项目标题是什么？"))

    assert response.citations
    assert response.citations[0].page_no == 3
