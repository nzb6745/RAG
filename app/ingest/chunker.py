import json
from pathlib import Path

from app.core.settings import get_settings
from app.ingest.models import ParsedBlock, ParsedDocument
from app.ingest.parser_utils import TABLE_BLOCK_PREFIX, build_blocks_from_page


class Chunker:
    """文档切片器。"""

    def __init__(self) -> None:
        settings = get_settings()
        self.max_chunk_size = settings.max_chunk_size
        self.min_chunk_size = settings.min_chunk_size

    def chunk_document(self, parsed: ParsedDocument, output_dir: Path) -> list[dict]:
        """优先使用结构化块切片，并保留页码、区块和表格元数据。"""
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
            if block.is_table:
                if pending_text and pending_meta:
                    chunks.extend(self._emit_text_chunks(parsed, pending_meta, pending_text))
                    pending_text = ""
                    pending_meta = None
                chunks.append(self._build_chunk(parsed, block, block.text, suffix="table"))
                chunks.extend(self._emit_table_row_chunks(parsed, block))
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

    def _emit_text_chunks(
        self,
        parsed: ParsedDocument,
        block: ParsedBlock,
        text: str,
    ) -> list[dict]:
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
                buffer += sentence
                continue
            if buffer:
                chunks.append(self._build_chunk(parsed, block, buffer.strip(), suffix=f"text{part_index}"))
                part_index += 1
            buffer = sentence

        if buffer:
            chunks.append(self._build_chunk(parsed, block, buffer.strip(), suffix=f"text{part_index}"))
        return chunks

    def _emit_table_row_chunks(self, parsed: ParsedDocument, block: ParsedBlock) -> list[dict]:
        lines = [line.strip() for line in block.rows if line.strip()]
        if not lines:
            return []

        if TABLE_BLOCK_PREFIX in lines:
            prefix_index = lines.index(TABLE_BLOCK_PREFIX)
            caption_lines = lines[:prefix_index]
            table_rows = lines[prefix_index + 1 :]
        else:
            caption_lines = []
            table_rows = lines

        header_lines = [row for row in table_rows[:2] if row]
        row_chunks: list[dict] = []

        for row_index, row in enumerate(table_rows, start=1):
            if not row or row == TABLE_BLOCK_PREFIX:
                continue

            if row in header_lines and not self._line_has_numeric_value(row):
                continue

            context_parts = [TABLE_BLOCK_PREFIX]
            context_parts.extend(caption_lines[-2:])
            context_parts.extend(header_lines[:1])
            if row not in context_parts:
                context_parts.append(row)

            row_text = "\n".join(part for part in context_parts if part).strip()
            if not row_text or row_text == TABLE_BLOCK_PREFIX:
                continue

            row_chunks.append(self._build_chunk(parsed, block, row_text, suffix=f"row{row_index}"))

        return row_chunks

    def _build_chunk(
        self,
        parsed: ParsedDocument,
        block: ParsedBlock,
        content: str,
        *,
        suffix: str,
    ) -> dict:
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

    def _line_has_numeric_value(self, text: str) -> bool:
        return any(char.isdigit() for char in text)
