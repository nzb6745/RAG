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
    service.generator.llm_client = StubLlmClient("Insufficient evidence, refusing to answer.")

    response = service.ask(QueryRequest(document_id="missing-doc", question="Question not in document"))

    assert response.needs_human_check is True
    assert response.refusal_reason is not None
    assert response.answer == "Insufficient evidence, refusing to answer."


def test_query_service_returns_citation():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-2",
        [
            {
                "chunk_id": "chunk-1",
                "document_id": "doc-2",
                "content": "Use the meter only after checking the range and probe connection.",
                "page_no": 2,
                "source_file": "demo.pdf",
                "section_title": "Page 2",
                "is_table": False,
            }
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient(
        "According to page 2, check the range and probe connection before use."
    )

    response = service.ask(QueryRequest(document_id="doc-2", question="What should be checked before using the meter?"))

    assert response.citations
    assert response.citations[0].page_no == 2
    assert "probe connection" in response.answer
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
                "content": "Table content:\nFinancial liabilities total | 702,404,052,502.15 | 1,425,380,340,259.77",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "Page 5",
                "is_table": True,
            }
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient(
        "According to the table, the total financial liabilities are 1,425,380,340,259.77."
    )

    response = service.ask(QueryRequest(document_id="doc-table", question="What is the total financial liabilities amount?"))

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
                "content": "No text extracted from this page. OCR is recommended.",
                "page_no": 6,
                "source_file": "demo.pdf",
                "section_title": "Page 6",
                "is_table": False,
            },
            {
                "chunk_id": "chunk-real",
                "document_id": "doc-placeholder",
                "content": "Page 90 title: 41 Other comprehensive income.",
                "page_no": 3,
                "source_file": "demo.pdf",
                "section_title": "Page 3",
                "is_table": False,
            },
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("The title on page 90 is 41 Other comprehensive income.")

    response = service.ask(QueryRequest(document_id="doc-placeholder", question="What is the title on page 90?"))

    assert response.citations
    assert response.citations[0].page_no == 3
    assert "41 Other comprehensive income" in response.answer


def test_query_service_uses_same_final_evidence_set_for_llm_and_response():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-evidence",
        [
            {
                "chunk_id": f"chunk-{index}",
                "document_id": "doc-evidence",
                "content": f"Sunrise Capital Holdings V Limited line {index} 100{index}",
                "page_no": index,
                "source_file": "demo.pdf",
                "section_title": f"Page {index}",
                "is_table": True,
            }
            for index in range(1, 8)
        ],
    )
    llm_client = StubLlmClient("Answer generated from the final evidence set.")
    service = QueryService()
    service.generator.llm_client = llm_client

    response = service.ask(
        QueryRequest(
            document_id="doc-evidence",
            question="What amount information is available for Sunrise Capital Holdings V Limited?",
            top_k=6,
        )
    )

    assert len(response.citations) == 6
    prompt = llm_client.prompts[0]
    assert "[证据6]" in prompt or "[璇佹嵁6]" in prompt
    assert "[证据7]" not in prompt and "[璇佹嵁7]" not in prompt


def test_query_service_promotes_text_row_as_primary_citation():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-primary",
        [
            {
                "chunk_id": "chunk-name-only",
                "document_id": "doc-primary",
                "content": "Alfalah CLSA Securities (Private) Limited",
                "page_no": 2,
                "source_file": "demo.pdf",
                "section_title": "Page 2",
                "block_type": "text",
                "is_table": False,
            },
            {
                "chunk_id": "chunk-text-row",
                "document_id": "doc-primary",
                "content": "[source=pdf] [type=text_row] 被投资单位名称：Alfalah CLSA Securities (Private) Limited，2024 年 1 月 1 日：3,118,354.73，本年增加：-，本年减少：3,118,354.73，2024 年 12 月 31 日：-，减值准备：-。",
                "page_no": 2,
                "source_file": "demo.pdf",
                "section_title": "Page 2",
                "block_type": "text_row",
                "is_table": False,
            },
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("Answer based on the self-explanatory row.")

    response = service.ask(
        QueryRequest(
            document_id="doc-primary",
            question="Alfalah CLSA Securities (Private) Limited 的账面价值、本年增加、本年减少、2024年12月31日账面价值是多少",
            top_k=2,
        )
    )

    assert response.primary_citation is not None
    assert response.primary_citation.chunk_id == "chunk-text-row"
    assert response.citations[0].chunk_id == "chunk-text-row"
    assert response.citations[0].is_primary is True


def test_query_service_returns_full_citation_quote_without_truncation():
    long_content = "证据片段" * 80
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-long-quote",
        [
            {
                "chunk_id": "chunk-long-quote",
                "document_id": "doc-long-quote",
                "content": long_content,
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "Page 5",
                "block_type": "text_row",
                "is_table": False,
            }
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("Answer based on the full evidence.")

    response = service.ask(
        QueryRequest(
            document_id="doc-long-quote",
            question="这个证据片段讲了什么？",
            top_k=1,
        )
    )

    assert response.primary_citation is not None
    assert response.primary_citation.quote == long_content
    assert len(response.primary_citation.quote) > 200


def test_query_service_prefers_structured_table_row_for_total_amount_question():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-fin-total",
        [
            {
                "chunk_id": "chunk-plain-total",
                "document_id": "doc-fin-total",
                "content": "金融负债合计 702,404,052,502.15 446,766,816,644.37 115,853,110,725.15 110,617,847,487.76 30,787,919,598.90 18,950,593,301.44 1,425,380,340,259.77",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "Page 5",
                "block_type": "text",
                "is_table": False,
            },
            {
                "chunk_id": "chunk-table-row-total",
                "document_id": "doc-fin-total",
                "content": "[source=pdf] [type=table_row] 项目：金融负债合计，子项目：-，即期偿还：702,404,052,502.15，3个月内：446,766,816,644.37，3个月至1年：115,853,110,725.15，1至5年：110,617,847,487.76，5年以上：30,787,919,598.90，无期限：18,950,593,301.44，合计：1,425,380,340,259.77。",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "Page 5",
                "block_type": "table_row",
                "is_table": True,
            },
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("依据表格内容，金融负债合计为 1,425,380,340,259.77。")

    response = service.ask(
        QueryRequest(
            document_id="doc-fin-total",
            question="金融负债合计是多少？",
            top_k=2,
        )
    )

    assert response.primary_citation is not None
    assert response.primary_citation.chunk_id == "chunk-table-row-total"
    assert response.citations[0].chunk_id == "chunk-table-row-total"


def test_query_service_prefers_structured_table_row_for_short_term_borrowing_question():
    store = LocalVectorStore(requested_backend="local")
    store.upsert_document(
        "doc-short-term",
        [
            {
                "chunk_id": "chunk-plain-short-term",
                "document_id": "doc-short-term",
                "content": "非衍生金融负债：短期借款 390,209,470.57 25,784,019,804.81 1,083,362,114.64 27,257,591,390.02",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "Page 5",
                "block_type": "text",
                "is_table": False,
            },
            {
                "chunk_id": "chunk-table-row-short-term",
                "document_id": "doc-short-term",
                "content": "[source=pdf] [type=table_row] 项目：短期借款，子项目：-，即期偿还：390,209,470.57，3个月内：25,784,019,804.81，3个月至1年：1,083,362,114.64，合计：27,257,591,390.02。",
                "page_no": 5,
                "source_file": "demo.pdf",
                "section_title": "Page 5",
                "block_type": "table_row",
                "is_table": True,
            },
        ],
    )
    service = QueryService()
    service.generator.llm_client = StubLlmClient("依据表格内容，短期借款这一行包括即期偿还、3个月内、3个月至1年和合计金额。")

    response = service.ask(
        QueryRequest(
            document_id="doc-short-term",
            question="非衍生金融负债：短期借款是多少？",
            top_k=2,
        )
    )

    assert response.primary_citation is not None
    assert response.primary_citation.chunk_id == "chunk-table-row-short-term"
    assert response.citations[0].chunk_id == "chunk-table-row-short-term"
