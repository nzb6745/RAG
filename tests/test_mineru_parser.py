import json

from app.ingest.mineru_parser import MinerUParser


def test_build_pages_from_content_list_skips_pypdf_full_page_blocks_when_mineru_blocks_exist(tmp_path):
    content_list_path = tmp_path / "content_list.json"
    content_list_path.write_text(
        json.dumps(
            [
                {
                    "page_idx": 0,
                    "type": "text",
                    "text": "MinerU structured text block",
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    parser = MinerUParser()
    pages = parser._build_pages_from_content_list(  # noqa: SLF001
        content_list_path,
        {1: "This is an extra PyPDF paragraph that should not be appended as a full-page duplicate block."},
    )

    texts = [block.text for block in pages[0].blocks]
    assert any("MinerU structured text block" in text for text in texts)
    assert not any("extra PyPDF paragraph" in text for text in texts)


def test_build_pages_from_content_list_keeps_pypdf_full_page_blocks_as_fallback(tmp_path):
    content_list_path = tmp_path / "content_list.json"
    content_list_path.write_text("[]", encoding="utf-8")

    parser = MinerUParser()
    pages = parser._build_pages_from_content_list(  # noqa: SLF001
        content_list_path,
        {1: "This is the only available PyPDF page text."},
    )

    texts = [block.text for block in pages[0].blocks]
    assert any("only available PyPDF page text" in text for text in texts)
