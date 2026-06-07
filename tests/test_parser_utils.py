from app.ingest.parser_utils import (
    build_blocks_from_page,
    build_table_group_text,
    build_table_row_text,
    build_table_summary_text,
    normalize_page_text,
    parse_table_block_to_structured_payload,
)


def test_build_blocks_from_page_extracts_html_table():
    page_text = """Intro text\n\n<table><tr><td>Item</td><td>Amount</td></tr><tr><td>Financial liabilities total</td><td>1,425,380,340,259.77</td></tr></table>\n\nTail text"""

    blocks = build_blocks_from_page(5, page_text)

    assert len(blocks) == 3
    assert blocks[1].is_table is True
    assert blocks[1].table_headers == ["Item", "Amount"]
    assert blocks[1].table_rows_structured[0]["entity_name"] == "Financial liabilities total"


def test_parse_table_payload_from_markdown_table():
    block_text = "表格内容：\nItem | Price | Stock\nApple | 5 yuan | 100\nBanana | 3 yuan | 200"

    payload = parse_table_block_to_structured_payload(block_text, "Fruit Inventory")

    assert payload["table_title"] == "Fruit Inventory"
    assert payload["headers"] == ["Item", "Price", "Stock"]
    assert payload["structured_rows"][0]["cells"]["Price"] == "5 yuan"
    assert payload["structured_rows"][1]["entity_name"] == "Banana"


def test_build_table_row_text_is_self_explanatory():
    row_text = build_table_row_text(
        "table-1",
        "Fruit Inventory",
        1,
        {"Item": "Apple", "Price": "5 yuan", "Stock": "100"},
        "Apple",
        2,
    )

    assert "[type=table_row]" in row_text
    assert "[title=Fruit Inventory]" in row_text
    assert "Item：Apple" in row_text
    assert "Price：5 yuan" in row_text
    assert "Stock：100" in row_text


def test_build_table_group_text_contains_multiple_rows():
    group_text = build_table_group_text(
        "table-1",
        "Fruit Inventory",
        ["Item", "Price", "Stock"],
        [
            {
                "row_index": 1,
                "entity_name": "Apple",
                "cells": {"Item": "Apple", "Price": "5 yuan", "Stock": "100"},
            },
            {
                "row_index": 2,
                "entity_name": "Banana",
                "cells": {"Item": "Banana", "Price": "3 yuan", "Stock": "200"},
            },
        ],
        1,
        2,
    )

    assert "[type=table_group]" in group_text
    assert "Item：Apple" in group_text
    assert "Item：Banana" in group_text


def test_build_table_summary_text_contains_headers_and_examples():
    summary_text = build_table_summary_text(
        "table-1",
        "Fruit Inventory",
        ["Item", "Price", "Stock"],
        ["Apple", "Banana"],
        2,
    )

    assert "[type=table_summary]" in summary_text
    assert "Price" in summary_text
    assert "Apple" in summary_text
    assert "Banana" in summary_text


def test_space_aligned_financial_table_can_be_structured():
    page_text = "Name  Opening  Increase  Closing\nSunrise V  4,047,689.40  5,364,712.83  8,662,201.73\nSunrise IV  12,463,665.67  6,821,402.63  19,206,157.98"

    blocks = build_blocks_from_page(44, page_text)

    assert len(blocks) == 1
    assert blocks[0].is_table is True
    assert blocks[0].table_headers == ["Name", "Opening", "Increase", "Closing"]
    assert blocks[0].table_rows_structured[0]["cells"]["Increase"] == "5,364,712.83"


def test_normalize_page_text_removes_html_and_image_noise():
    page_text = "![](images/example.jpg)\n<table><tr><td>Item</td><td>Amount</td></tr></table>"

    normalized = normalize_page_text(page_text)

    assert "images/example.jpg" not in normalized
    assert "<table>" not in normalized
    assert "Item" in normalized
