import json
from pathlib import Path

from app.core.settings import get_settings
from app.ingest.models import ParsedBlock, ParsedDocument
from app.ingest.parser_utils import (
    build_blocks_from_page,
    build_table_group_text,
    build_table_row_text,
    build_table_summary_text,
    parse_table_block_to_structured_payload,
)


class Chunker:
    """Document chunker."""

    def __init__(self) -> None:
        settings = get_settings()
        self.max_chunk_size = settings.max_chunk_size
        self.min_chunk_size = settings.min_chunk_size
        self.table_group_size = 3

    def chunk_document(self, parsed: ParsedDocument, output_dir: Path) -> list[dict]:
        chunks: list[dict] = []

        for page in parsed.pages:
            page_blocks = page.blocks or build_blocks_from_page(page.page_no, page.text)
            block_chunks = self._chunk_page_blocks(parsed, page_blocks)
            chunks.extend(block_chunks)

        chunks_path = output_dir / "chunks.json"
        chunks_path.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
        return chunks

    def _chunk_page_blocks(self, parsed: ParsedDocument, blocks: list[ParsedBlock]) -> list[dict]:
        chunks: list[dict] = []
        pending_text = ""
        pending_meta: ParsedBlock | None = None

        for block in blocks:
            if block.is_table or block.block_type == "text_row":
                if pending_text and pending_meta:
                    chunks.extend(self._emit_text_chunks(parsed, pending_meta, pending_text))
                    pending_text = ""
                    pending_meta = None
                if block.is_table:
                    chunks.extend(self._emit_table_chunks(parsed, block))
                else:
                    chunks.extend(self._emit_text_row_chunks(parsed, block))
                continue

            text = block.text.strip()
            if not text:
                continue

            if not pending_text:
                pending_text = text
                pending_meta = block
                continue

            if len(pending_text) < self.min_chunk_size and len(pending_text) + len(text) <= self.max_chunk_size:
                pending_text = f"{pending_text}\n\n{text}"
                continue

            chunks.extend(self._emit_text_chunks(parsed, pending_meta, pending_text))
            pending_text = text
            pending_meta = block

        if pending_text and pending_meta:
            chunks.extend(self._emit_text_chunks(parsed, pending_meta, pending_text))

        return chunks

    def _emit_text_chunks(self, parsed: ParsedDocument, block: ParsedBlock, text: str) -> list[dict]:
        text = text.strip()
        if not text:
            return []

        if len(text) <= self.max_chunk_size:
            return [self._build_chunk(parsed, block, text, suffix="text1")]

        sentences = self._split_sentences(text)
        chunks: list[dict] = []
        buffer = ""
        part_index = 1

        for sentence in sentences:
            if len(buffer) + len(sentence) <= self.max_chunk_size:
                buffer = f"{buffer}{sentence}" if buffer else sentence
                continue
            if buffer:
                chunks.append(self._build_chunk(parsed, block, buffer.strip(), suffix=f"text{part_index}"))
                part_index += 1
            buffer = sentence

        if buffer:
            chunks.append(self._build_chunk(parsed, block, buffer.strip(), suffix=f"text{part_index}"))
        return chunks

    def _emit_text_row_chunks(self, parsed: ParsedDocument, block: ParsedBlock) -> list[dict]:
        text = block.text.strip()
        if not text:
            return []
        return [self._build_chunk(parsed, block, text, suffix="textrow1")]

    def _emit_table_chunks(self, parsed: ParsedDocument, block: ParsedBlock) -> list[dict]:
        payload = self._get_table_payload(block)
        table_id = self._build_table_id(parsed, block)

        if not payload["structured_rows"]:
            return [
                self._build_table_chunk(
                    parsed,
                    block,
                    block.text,
                    suffix="table_summary",
                    table_id=table_id,
                    table_title=payload["table_title"],
                    table_layer="table_summary",
                    column_headers=payload["headers"],
                    structured_data={},
                )
            ]

        chunks: list[dict] = []
        summary_chunk = self._emit_table_summary_chunk(parsed, block, payload, table_id)
        if summary_chunk is not None:
            chunks.append(summary_chunk)
        chunks.extend(self._emit_table_group_chunks(parsed, block, payload, table_id))
        chunks.extend(self._emit_table_row_chunks(parsed, block, payload, table_id))
        return chunks

    def _emit_table_summary_chunk(self, parsed: ParsedDocument, block: ParsedBlock, payload: dict, table_id: str) -> dict | None:
        summary_text = build_table_summary_text(
            table_id,
            payload["table_title"],
            payload["headers"],
            payload["meta"].get("entity_examples", []),
            block.page_no,
        )
        if not summary_text.strip():
            return None
        return self._build_table_chunk(
            parsed,
            block,
            summary_text,
            suffix="table_summary",
            table_id=table_id,
            table_title=payload["table_title"],
            table_layer="table_summary",
            column_headers=payload["headers"],
            structured_data={
                "headers": payload["headers"],
                "entity_examples": payload["meta"].get("entity_examples", []),
            },
        )

    def _emit_table_group_chunks(self, parsed: ParsedDocument, block: ParsedBlock, payload: dict, table_id: str) -> list[dict]:
        group_chunks: list[dict] = []
        for group_index, group_rows in enumerate(self._group_table_rows(payload["structured_rows"]), start=1):
            group_text = build_table_group_text(
                table_id,
                payload["table_title"],
                payload["headers"],
                group_rows,
                group_index,
                block.page_no,
            )
            group_chunks.append(
                self._build_table_chunk(
                    parsed,
                    block,
                    group_text,
                    suffix=f"table_group{group_index}",
                    table_id=table_id,
                    table_title=payload["table_title"],
                    table_layer="table_group",
                    column_headers=payload["headers"],
                    group_index=group_index,
                    structured_data={
                        "rows": [row["cells"] for row in group_rows],
                        "entities": [row.get("entity_name", "") for row in group_rows],
                    },
                )
            )
        return group_chunks

    def _emit_table_row_chunks(self, parsed: ParsedDocument, block: ParsedBlock, payload: dict, table_id: str) -> list[dict]:
        row_chunks: list[dict] = []
        for row in payload["structured_rows"]:
            row_text = build_table_row_text(
                table_id,
                payload["table_title"],
                row["row_index"],
                row["cells"],
                row.get("entity_name", ""),
                block.page_no,
            )
            row_chunks.append(
                self._build_table_chunk(
                    parsed,
                    block,
                    row_text,
                    suffix=f"table_row{row['row_index']}",
                    table_id=table_id,
                    table_title=payload["table_title"],
                    table_layer="table_row",
                    row_index=row["row_index"],
                    row_entity_name=row.get("entity_name", ""),
                    column_headers=payload["headers"],
                    structured_data=row["cells"],
                    group_index=self._resolve_group_index(row["row_index"]),
                )
            )
        return row_chunks

    def _group_table_rows(self, structured_rows: list[dict]) -> list[list[dict]]:
        return [
            structured_rows[index : index + self.table_group_size]
            for index in range(0, len(structured_rows), self.table_group_size)
        ]

    def _resolve_group_index(self, row_index: int) -> int:
        return ((row_index - 1) // self.table_group_size) + 1

    def _build_table_id(self, parsed: ParsedDocument, block: ParsedBlock) -> str:
        return f"{parsed.document_id}-{block.block_id}-table"

    def _get_table_payload(self, block: ParsedBlock) -> dict:
        if block.table_rows_structured:
            return {
                "table_title": block.table_title or block.section_title,
                "headers": block.table_headers,
                "structured_rows": block.table_rows_structured,
                "meta": block.table_meta,
            }
        return parse_table_block_to_structured_payload(block.text, block.section_title)

    def _build_chunk(self, parsed: ParsedDocument, block: ParsedBlock, content: str, *, suffix: str) -> dict:
        return {
            "chunk_id": f"{parsed.document_id}-{block.block_id}-{suffix}",
            "document_id": parsed.document_id,
            "content": content,
            "page_no": block.page_no,
            "source_file": parsed.source_file,
            "section_title": block.section_title,
            "block_id": block.block_id,
            "block_type": block.block_type,
            "is_table": block.is_table,
            "parser_name": parsed.parser_name,
        }

    def _build_table_chunk(
        self,
        parsed: ParsedDocument,
        block: ParsedBlock,
        content: str,
        *,
        suffix: str,
        table_id: str,
        table_title: str,
        table_layer: str,
        column_headers: list[str],
        structured_data: dict,
        row_index: int | None = None,
        group_index: int | None = None,
        row_entity_name: str = "",
    ) -> dict:
        base = self._build_chunk(parsed, block, content, suffix=suffix)
        base.update(
            {
                "block_type": table_layer,
                "table_id": table_id,
                "table_title": table_title,
                "table_layer": table_layer,
                "row_index": row_index,
                "group_index": group_index,
                "row_entity_name": row_entity_name,
                "column_headers": column_headers,
                "structured_data": structured_data,
            }
        )
        return base

    def _split_sentences(self, text: str) -> list[str]:
        separators = "。！？；.!?;\n"
        sentences: list[str] = []
        buffer = ""

        for char in text:
            buffer += char
            if char in separators:
                stripped = buffer.strip()
                if stripped:
                    sentences.append(stripped)
                buffer = ""

        if buffer.strip():
            sentences.append(buffer.strip())
        return sentences
