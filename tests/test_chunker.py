from app.ingest.chunker import Chunker
from app.ingest.models import ParsedBlock, ParsedDocument, ParsedPage


def test_chunker_keeps_page_metadata(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-1",
        source_file="demo.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="# Page 1\n\nThis is the first page.",
        pages=[
            ParsedPage(
                page_no=1,
                text="This is the first page.\n\nHere is another paragraph.",
                blocks=[
                    ParsedBlock(
                        block_id="p1-b1",
                        page_no=1,
                        block_type="text",
                        text="This is the first page.",
                        section_title="Page 1",
                    ),
                    ParsedBlock(
                        block_id="p1-b2",
                        page_no=1,
                        block_type="text",
                        text="Here is another paragraph.",
                        section_title="Page 1",
                    ),
                ],
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)

    assert len(chunks) >= 1
    assert chunks[0]["page_no"] == 1
    assert chunks[0]["source_file"] == "demo.pdf"
    assert chunks[0]["parser_name"] == "mineru"
    assert "content" in chunks[0]


def test_chunker_emits_three_table_layers(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-table",
        source_file="table.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=1,
                text="Item  Price  Stock\nApple  5 yuan  100\nBanana  3 yuan  200\nOrange  4 yuan  150",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)
    layers = {chunk["table_layer"] for chunk in chunks if chunk.get("is_table")}

    assert "table_summary" in layers
    assert "table_group" in layers
    assert "table_row" in layers


def test_table_row_chunk_is_self_explanatory(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-row",
        source_file="table.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=44,
                text="Name  Opening  Increase  Decrease  Closing\nSunrise Capital Holdings V Limited  4,047,689.40  5,364,712.83  750,200.50  8,662,201.73",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)
    row_chunk = next(chunk for chunk in chunks if chunk.get("table_layer") == "table_row")

    assert "[type=table_row]" in row_chunk["content"]
    assert "Sunrise Capital Holdings V Limited" in row_chunk["content"]
    assert "Increase：5,364,712.83" in row_chunk["content"]
    assert row_chunk["row_entity_name"] == "Sunrise Capital Holdings V Limited"


def test_table_group_chunk_contains_multiple_rows(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-group",
        source_file="table.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=1,
                text="Item  Price  Stock\nApple  5 yuan  100\nBanana  3 yuan  200\nOrange  4 yuan  150\nPear  6 yuan  120",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)
    group_chunks = [chunk for chunk in chunks if chunk.get("table_layer") == "table_group"]

    assert group_chunks
    assert any("Item：Apple" in chunk["content"] and "Item：Banana" in chunk["content"] for chunk in group_chunks)


def test_table_chunks_share_same_table_id(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-table-id",
        source_file="table.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[ParsedPage(page_no=1, text="Item  Price\nApple  5 yuan\nBanana  3 yuan")],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)
    table_ids = {chunk["table_id"] for chunk in chunks if chunk.get("is_table")}

    assert len(table_ids) == 1


def test_chunker_keeps_text_chunk_logic_for_non_table_blocks(tmp_path):
    chunker = Chunker()
    parsed = ParsedDocument(
        document_id="doc-plain",
        source_file="plain.pdf",
        pdf_type="text",
        parser_name="mineru",
        markdown="",
        pages=[
            ParsedPage(
                page_no=1,
                text="This section explains the installation procedure. Check power, cable and grounding before use.",
            )
        ],
    )

    chunks = chunker.chunk_document(parsed, tmp_path)

    assert chunks[0]["is_table"] is False
    assert chunks[0].get("table_layer") is None
