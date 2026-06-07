import html
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from pypdf import PdfReader

from app.core.settings import get_settings
from app.ingest.models import ParsedBlock, ParsedDocument, ParsedPage
from app.ingest.parser_utils import (
    PLACEHOLDER_TEXT,
    TABLE_BLOCK_PREFIX,
    build_blocks_from_page,
    detect_pdf_type_from_pages,
    normalize_table_block,
    normalize_text_block,
    parse_table_block_to_structured_payload,
    split_markdown_pages,
)


logger = logging.getLogger(__name__)


class MinerUParser:
    """MinerU 主解析器。"""

    parser_name = "mineru"

    def parse(self, document_id: str, pdf_path: Path, output_dir: Path) -> ParsedDocument:
        """调用 MinerU，并优先消费结构化中间产物。"""
        mineru_cmd = self._resolve_mineru_command()
        if not mineru_cmd:
            raise RuntimeError("未找到 mineru 命令。")

        cmd = [mineru_cmd, "-p", str(pdf_path), "-o", str(output_dir), "--source", "local"]
        settings = get_settings()
        if settings.mineru_pipeline_model_dir:
            cmd.extend(["--backend", "pipeline"])

        try:
            result = subprocess.run(
                cmd,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self._build_env(),
            )
        except Exception as exc:  # pragma: no cover - 系统命令异常分支
            raise RuntimeError(f"调用 MinerU 失败：{exc}") from exc

        if result.returncode != 0:
            stderr = result.stderr.strip() or "未知错误"
            raise RuntimeError(f"MinerU 返回非零状态码：{stderr}")

        candidate_dirs = [
            output_dir / pdf_path.stem / "hybrid_auto",
            output_dir / pdf_path.stem / "auto",
            output_dir / pdf_path.stem / "pipeline",
        ]
        md_path = self._resolve_markdown_path(candidate_dirs, pdf_path.stem)
        if md_path is None:
            raise RuntimeError("MinerU 未输出预期的 Markdown 文件。")

        content_list_path = self._resolve_content_list_path(candidate_dirs, pdf_path.stem)
        markdown = md_path.read_text(encoding="utf-8")
        pypdf_page_texts = self._extract_pypdf_page_texts(pdf_path)

        if content_list_path and content_list_path.exists():
            pages = self._build_pages_from_content_list(content_list_path, pypdf_page_texts)
            parse_strategy = "mineru_content_list_with_pypdf_text_layer"
        else:
            pages = split_markdown_pages(markdown)
            parse_strategy = "mineru_markdown_fallback"

        pdf_type, pdf_type_metadata = detect_pdf_type_from_pages(pages)

        return ParsedDocument(
            document_id=document_id,
            source_file=pdf_path.name,
            pdf_type=pdf_type,
            parser_name=self.parser_name,
            markdown=markdown,
            pages=pages,
            parse_metadata={
                "requested_primary_parser": self.parser_name,
                "effective_parser": self.parser_name,
                "parse_strategy": parse_strategy,
                "fallback_used": False,
                "pdf_type_detection": pdf_type_metadata,
                "mineru_output_path": str(md_path),
                "mineru_content_list_path": str(content_list_path) if content_list_path else "",
                "pypdf_text_layer_used": bool(pypdf_page_texts),
            },
        )

    def _resolve_mineru_command(self) -> str | None:
        settings = get_settings()
        candidates = [
            settings.mineru_executable_path,
            str(Path(sys.executable).with_name("mineru.exe")),
            str(Path(sys.executable).with_name("mineru")),
            shutil.which("mineru"),
        ]
        for candidate in candidates:
            if candidate and Path(candidate).exists():
                return candidate
        return None

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        settings = get_settings()
        if settings.mineru_pipeline_model_dir:
            env["MINERU_MODEL_SOURCE"] = "local"
            env["MINERU_MODEL_PATH"] = settings.mineru_pipeline_model_dir
            env["MINERU_PIPELINE_MODEL_DIR"] = settings.mineru_pipeline_model_dir
        if settings.mineru_vlm_model_dir:
            env["MINERU_VLM_MODEL_DIR"] = settings.mineru_vlm_model_dir
        return env

    def _resolve_markdown_path(self, output_dirs: list[Path], stem: str) -> Path | None:
        for output_dir in output_dirs:
            md_path = output_dir / f"{stem}.md"
            if md_path.exists():
                return md_path
        return None

    def _resolve_content_list_path(self, output_dirs: list[Path], stem: str) -> Path | None:
        for output_dir in output_dirs:
            content_list_path = output_dir / f"{stem}_content_list.json"
            if content_list_path.exists():
                return content_list_path
        return None

    def _extract_pypdf_page_texts(self, pdf_path: Path) -> dict[int, str]:
        try:
            reader = PdfReader(str(pdf_path))
        except Exception as exc:  # pragma: no cover - PDF 文件异常分支
            logger.warning("PyPDF 补充文本层读取失败：%s", exc)
            return {}

        page_texts: dict[int, str] = {}
        for index, page in enumerate(reader.pages, start=1):
            text = normalize_text_block((page.extract_text() or "").strip())
            if text:
                page_texts[index] = text
        return page_texts

    def _build_pages_from_content_list(
        self,
        content_list_path: Path,
        pypdf_page_texts: dict[int, str],
    ) -> list[ParsedPage]:
        data = json.loads(content_list_path.read_text(encoding="utf-8"))
        items_by_page: dict[int, list[dict]] = defaultdict(list)

        max_page_idx = -1
        for item in data:
            page_idx = int(item.get("page_idx", -1))
            if page_idx < 0:
                continue
            items_by_page[page_idx + 1].append(item)
            max_page_idx = max(max_page_idx, page_idx)

        total_pages = max(max_page_idx + 1, len(pypdf_page_texts), 1)
        pages: list[ParsedPage] = []

        for page_no in range(1, total_pages + 1):
            section_title = f"第 {page_no} 页"
            page_items = self._merge_adjacent_table_items(items_by_page.get(page_no, []), section_title)
            block_payloads: list[dict] = []
            seen_signatures: set[str] = set()

            def add_payload(payload: dict) -> None:
                normalized = payload["text"].strip()
                if not normalized:
                    return
                signature = self._build_signature(normalized)
                if signature in seen_signatures:
                    return
                seen_signatures.add(signature)
                payload["text"] = normalized
                block_payloads.append(payload)

            for item in page_items:
                item_type = item.get("type", "")
                if item_type == "table":
                    table_payload = self._build_table_payload_from_item(item, section_title)
                    add_payload(
                        {
                            "text": table_payload["text"],
                            "block_type": "table",
                            "is_table": True,
                            "table_title": table_payload["table_title"],
                            "table_headers": table_payload["headers"],
                            "table_rows_structured": table_payload["structured_rows"],
                            "table_meta": table_payload["meta"],
                        }
                    )
                    continue

                if item_type not in {"text", "discarded"}:
                    continue

                text = normalize_text_block(str(item.get("text", "")))
                if self._should_skip_text_block(text):
                    continue
                add_payload(
                    {
                        "text": text,
                        "block_type": "text",
                        "is_table": False,
                        "table_title": "",
                        "table_headers": [],
                        "table_rows_structured": [],
                        "table_meta": {},
                    }
                )

            pypdf_text = pypdf_page_texts.get(page_no, "")
            if pypdf_text:
                # When MinerU already returned page-level structured blocks, PyPDF full-page
                # parsing mostly creates duplicate noisy text/table blocks that pollute retrieval.
                if not block_payloads:
                    for block in build_blocks_from_page(page_no, pypdf_text):
                        if not block.is_table and self._should_skip_text_block(block.text):
                            continue
                        add_payload(
                            {
                                "text": block.text,
                                "block_type": block.block_type,
                                "is_table": block.is_table,
                                "table_title": block.table_title,
                                "table_headers": block.table_headers,
                                "table_rows_structured": block.table_rows_structured,
                                "table_meta": block.table_meta,
                            }
                        )
                for line_text in self._extract_pypdf_line_blocks(pypdf_text):
                    add_payload(
                        {
                            "text": line_text,
                            "block_type": self._infer_pypdf_line_block_type(line_text),
                            "is_table": False,
                            "table_title": "",
                            "table_headers": [],
                            "table_rows_structured": [],
                            "table_meta": {},
                        }
                    )

            blocks: list[ParsedBlock] = []
            for index, payload in enumerate(block_payloads, start=1):
                block_text = payload["text"]
                is_table = bool(payload["is_table"])
                rows = [line.strip() for line in block_text.splitlines() if line.strip()] if is_table else []
                blocks.append(
                    ParsedBlock(
                        block_id=f"p{page_no}-b{index}",
                        page_no=page_no,
                        block_type=payload["block_type"],
                        text=block_text,
                        section_title=section_title,
                        is_table=is_table,
                        rows=rows,
                        table_title=payload.get("table_title", ""),
                        table_headers=payload.get("table_headers", []),
                        table_rows_structured=payload.get("table_rows_structured", []),
                        table_meta=payload.get("table_meta", {}),
                    )
                )

            if not blocks:
                placeholder_text = pypdf_text or PLACEHOLDER_TEXT
                blocks = [
                    ParsedBlock(
                        block_id=f"p{page_no}-b1",
                        page_no=page_no,
                        block_type="text",
                        text=placeholder_text,
                        section_title=section_title,
                        is_table=False,
                    )
                ]

            page_text = "\n\n".join(block.text for block in blocks if block.text).strip() or PLACEHOLDER_TEXT
            pages.append(ParsedPage(page_no=page_no, text=page_text, blocks=blocks))

        return pages

    def _build_table_payload_from_item(self, item: dict, section_title: str) -> dict:
        merged_payload = item.get("__merged_table_payload")
        if merged_payload is not None:
            return merged_payload

        table_text = self._build_structured_table_text_from_html(item)
        payload = parse_table_block_to_structured_payload(table_text, section_title)
        payload["text"] = table_text
        return payload

    def _build_structured_table_text(self, item: dict) -> str:
        caption_lines = self._normalize_structured_lines(item.get("table_caption", []))
        footnote_lines = self._normalize_structured_lines(item.get("table_footnote", []))
        body = str(item.get("table_body", "")).strip()

        parts: list[str] = []
        parts.extend(caption_lines)
        if body:
            parts.append(normalize_table_block(body))
        else:
            parts.append(TABLE_BLOCK_PREFIX)
        parts.extend(footnote_lines)
        return "\n".join(part for part in parts if part).strip()

    def _build_structured_table_text_from_html(self, item: dict) -> str:
        matrix = self._parse_html_table_matrix(str(item.get("table_body", "")).strip())
        if not matrix:
            return self._build_structured_table_text(item)

        caption_lines = self._normalize_structured_lines(item.get("table_caption", []))
        footnote_lines = self._normalize_structured_lines(item.get("table_footnote", []))
        row_lines = [" | ".join(row) for row in matrix if any(cell.strip() for cell in row)]
        return "\n".join([*caption_lines, TABLE_BLOCK_PREFIX, *row_lines, *footnote_lines]).strip()

    def _merge_adjacent_table_items(self, page_items: list[dict], section_title: str) -> list[dict]:
        merged_items: list[dict] = []
        index = 0

        while index < len(page_items):
            current = page_items[index]
            merged_with_leading_labels, consumed_count = self._try_merge_leading_label_list_with_table(
                page_items,
                index,
                section_title,
            )
            if merged_with_leading_labels is not None:
                merged_items.append(merged_with_leading_labels)
                index += consumed_count
                continue

            merged_with_labels, consumed_count = self._try_merge_table_with_following_label_list(
                page_items,
                index,
                section_title,
            )
            if merged_with_labels is not None:
                merged_items.append(merged_with_labels)
                index += consumed_count
                continue

            next_item = page_items[index + 1] if index + 1 < len(page_items) else None
            if next_item is not None:
                merged = self._try_merge_table_pair(current, next_item, section_title)
                if merged is not None:
                    merged_items.append(merged)
                    index += 2
                    continue
            merged_items.append(current)
            index += 1

        return merged_items

    def _try_merge_leading_label_list_with_table(
        self,
        page_items: list[dict],
        index: int,
        section_title: str,
    ) -> tuple[dict | None, int]:
        current = page_items[index]
        if current.get("type") != "text":
            return None, 0

        next_item = page_items[index + 1] if index + 1 < len(page_items) else None
        if next_item is None or next_item.get("type") != "table":
            return None, 0

        label_lines = self._extract_candidate_labels_from_text(str(current.get("text", "")))
        if not self._looks_like_entity_label_list(label_lines):
            return None, 0

        summary_lines: list[str] = []
        consumed_count = 2
        next_next = page_items[index + 2] if index + 2 < len(page_items) else None
        if next_next is not None and next_next.get("type") == "text":
            summary_lines = self._extract_summary_labels_from_text(str(next_next.get("text", "")))
            if summary_lines:
                consumed_count = 3

        merged_payload = self._build_bound_table_payload_from_table_item(
            next_item,
            label_lines,
            summary_lines,
            section_title,
        )
        if merged_payload is None:
            return None, 0

        return (
            {
                "type": "table",
                "page_idx": next_item.get("page_idx", -1),
                "table_caption": merged_payload["meta"].get("caption_lines", []),
                "table_footnote": merged_payload["meta"].get("footer_lines", []),
                "table_body": "",
                "__merged_table_payload": merged_payload,
            },
            consumed_count,
        )

    def _try_merge_table_with_following_label_list(
        self,
        page_items: list[dict],
        index: int,
        section_title: str,
    ) -> tuple[dict | None, int]:
        current = page_items[index]
        if current.get("type") != "table":
            return None, 0

        next_item = page_items[index + 1] if index + 1 < len(page_items) else None
        if next_item is None or next_item.get("type") != "text":
            return None, 0

        label_lines = self._extract_candidate_labels_from_text(str(next_item.get("text", "")))
        if not self._looks_like_entity_label_list(label_lines):
            return None, 0

        summary_lines: list[str] = []
        consumed_count = 2
        next_next = page_items[index + 2] if index + 2 < len(page_items) else None
        if next_next is not None and next_next.get("type") == "text":
            summary_lines = self._extract_summary_labels_from_text(str(next_next.get("text", "")))
            if summary_lines:
                consumed_count = 3

        table_payload = self._build_table_payload_from_item(current, section_title)
        merged_payload = self._build_bound_table_payload(table_payload, label_lines, summary_lines)
        if merged_payload is None:
            return None, 0

        return (
            {
                "type": "table",
                "page_idx": current.get("page_idx", -1),
                "table_caption": merged_payload["meta"].get("caption_lines", []),
                "table_footnote": merged_payload["meta"].get("footer_lines", []),
                "table_body": "",
                "__merged_table_payload": merged_payload,
            },
            consumed_count,
        )

    def _build_bound_table_payload_from_table_item(
        self,
        item: dict,
        label_lines: list[str],
        summary_lines: list[str],
        section_title: str,
    ) -> dict | None:
        matrix = self._parse_html_table_matrix(str(item.get("table_body", "")).strip())
        if matrix:
            merged_payload = self._build_bound_table_payload_from_matrix(
                item,
                matrix,
                label_lines,
                summary_lines,
                section_title,
            )
            if merged_payload is not None:
                return merged_payload

        table_payload = self._build_table_payload_from_item(item, section_title)
        return self._build_bound_table_payload(table_payload, label_lines, summary_lines)

    def _build_bound_table_payload_from_matrix(
        self,
        item: dict,
        matrix: list[list[str]],
        label_lines: list[str],
        summary_lines: list[str],
        section_title: str,
    ) -> dict | None:
        if len(matrix) < 3:
            return None

        header_row_index = 0
        if len(matrix[0]) == 1 and any(keyword in matrix[0][0] for keyword in ("年度", "期间")):
            header_row_index = 1
        if header_row_index >= len(matrix):
            return None

        headers = [normalize_text_block(cell) for cell in matrix[header_row_index] if normalize_text_block(cell)]
        if len(headers) < 4:
            return None
        if not any("增加" in header or "减少" in header for header in headers):
            return None

        data_rows: list[list[str]] = []
        for row in matrix[header_row_index + 1 :]:
            normalized_row = [normalize_text_block(cell) for cell in row]
            compact = [cell for cell in normalized_row if cell]
            if not compact:
                continue
            if self._looks_like_header_matrix_row(normalized_row):
                continue
            if sum(1 for cell in normalized_row if self._cell_has_number(cell)) < 1:
                continue
            cleaned_row = [self._clean_bound_value(cell) for cell in normalized_row[: len(headers)]]
            cleaned_row += ["-"] * max(0, len(headers) - len(cleaned_row))
            data_rows.append(cleaned_row[: len(headers)])

        all_labels = label_lines + summary_lines
        if not all_labels or len(data_rows) < len(all_labels):
            return None

        name_header = "被投资单位名称"
        bound_headers = [name_header] + headers
        structured_rows: list[dict] = []

        for row_index, (label, values) in enumerate(zip(all_labels, data_rows[: len(all_labels)]), start=1):
            cells = {name_header: label}
            for header, value in zip(headers, values):
                cells[header] = value
            structured_rows.append(
                {
                    "row_index": row_index,
                    "entity_name": label,
                    "cells": cells,
                    "values_ordered": [cells.get(header, "-") for header in bound_headers],
                }
            )

        table_title = self._resolve_table_title_from_item(item, section_title)
        table_text = self._build_merged_table_text(table_title, bound_headers, structured_rows)
        return {
            "text": table_text,
            "table_title": table_title,
            "headers": bound_headers,
            "structured_rows": structured_rows,
            "meta": {
                "caption_lines": self._normalize_structured_lines(item.get("table_caption", [])),
                "footer_lines": self._normalize_structured_lines(item.get("table_footnote", [])),
                "row_count": len(structured_rows),
                "entity_examples": label_lines[:4],
                "bound_from_leading_label_list": True,
                "summary_labels": summary_lines,
            },
        }

    def _resolve_table_title_from_item(self, item: dict, section_title: str) -> str:
        caption_lines = self._normalize_structured_lines(item.get("table_caption", []))
        for line in reversed(caption_lines):
            if line:
                return line
        return section_title

    def _looks_like_header_matrix_row(self, row: list[str]) -> bool:
        non_placeholder = [cell.strip("| ").strip() for cell in row if cell and cell.strip() and cell.strip() not in {"-", "|"}]
        if not non_placeholder:
            return True
        if any(re.search(r"\d", cell) for cell in non_placeholder):
            return False
        header_keywords = {"账面价值", "本年增加", "本年减少", "本期增加", "本期减少", "减值准备"}
        return all(cell in header_keywords for cell in non_placeholder)

    def _try_merge_table_pair(self, current: dict, next_item: dict, section_title: str) -> dict | None:
        if current.get("type") != "table" or next_item.get("type") != "table":
            return None

        left_payload = self._build_table_payload_from_item(current, section_title)
        right_payload = self._build_table_payload_from_item(next_item, section_title)
        right_matrix = self._parse_html_table_matrix(str(next_item.get("table_body", "")).strip())

        if not self._looks_like_label_table(left_payload):
            return None
        if not self._looks_like_numeric_table(right_matrix):
            return None

        merged_payload = self._build_merged_table_payload(left_payload, right_payload, right_matrix, section_title)
        if merged_payload is None:
            return None

        return {
            "type": "table",
            "page_idx": current.get("page_idx", next_item.get("page_idx", -1)),
            "table_caption": merged_payload["meta"].get("caption_lines", []),
            "table_footnote": merged_payload["meta"].get("footer_lines", []),
            "table_body": "",
            "__merged_table_payload": merged_payload,
        }

    def _build_merged_table_payload(
        self,
        left_payload: dict,
        right_payload: dict,
        right_matrix: list[list[str]],
        section_title: str,
    ) -> dict | None:
        left_header = left_payload.get("headers", [""])[0]
        labels = [row.get("entity_name", "") for row in left_payload.get("structured_rows", [])]
        data_labels = [label for label in labels if label and not label.endswith("：")]
        if not left_header or len(data_labels) < 2:
            return None

        right_headers = list(right_matrix[0]) if right_matrix else list(right_payload.get("headers", []))
        right_headers = [header.strip() for header in right_headers if header.strip()]
        if len(right_headers) < 2:
            return None

        regular_labels = list(data_labels)
        parent_label = ""
        if "应收合约金额" in data_labels[-1] and "应付合约金额" in data_labels[-1]:
            parent_label = data_labels[-2]
            regular_labels = data_labels[:-2]

        numeric_rows = self._extract_numeric_rows_from_matrix(right_matrix)
        if len(numeric_rows) < len(regular_labels):
            return None

        regular_rows = numeric_rows[: len(regular_labels)]
        trailing_rows = numeric_rows[len(regular_labels) :]
        include_child_label = bool(parent_label and trailing_rows)

        merged_headers = [left_header]
        if include_child_label:
            merged_headers.append("子项目")
        merged_headers.extend(right_headers)

        structured_rows: list[dict] = []
        for row_index, (label, values) in enumerate(zip(regular_labels, regular_rows), start=1):
            cells = {left_header: label}
            if include_child_label:
                cells["子项目"] = "-"
            cells.update(self._map_numeric_values_to_headers(right_headers, values))
            structured_rows.append(
                {
                    "row_index": row_index,
                    "entity_name": label,
                    "cells": cells,
                    "values_ordered": [cells.get(header, "-") for header in merged_headers],
                }
            )

        if include_child_label:
            child_labels = ["应收合约金额", "应付合约金额", "净额"]
            for child_label, values in zip(child_labels, trailing_rows):
                cells = {left_header: parent_label, "子项目": child_label}
                cells.update(self._map_numeric_values_to_headers(right_headers, values))
                structured_rows.append(
                    {
                        "row_index": len(structured_rows) + 1,
                        "entity_name": f"{parent_label}-{child_label}",
                        "cells": cells,
                        "values_ordered": [cells.get(header, "-") for header in merged_headers],
                    }
                )

        table_title = right_payload.get("table_title") or left_payload.get("table_title") or section_title
        table_text = self._build_merged_table_text(table_title, merged_headers, structured_rows)
        caption_lines = right_payload.get("meta", {}).get("caption_lines", [])
        section_labels = [label for label in labels if label.endswith("：")]

        return {
            "text": table_text,
            "table_title": table_title,
            "headers": merged_headers,
            "structured_rows": structured_rows,
            "meta": {
                "caption_lines": caption_lines,
                "footer_lines": right_payload.get("meta", {}).get("footer_lines", []),
                "row_count": len(structured_rows),
                "entity_examples": [row["entity_name"] for row in structured_rows[:4]],
                "merged_from_adjacent_tables": True,
                "section_labels": section_labels,
            },
        }

    def _build_bound_table_payload(
        self,
        table_payload: dict,
        label_lines: list[str],
        summary_lines: list[str],
    ) -> dict | None:
        headers = list(table_payload.get("headers", []))
        rows = list(table_payload.get("structured_rows", []))
        if len(headers) < 2 or not rows:
            return None

        while rows and self._looks_like_repeated_value_header_row(rows[0], headers):
            rows = rows[1:]

        all_labels = label_lines + summary_lines
        if len(rows) < len(all_labels) or not all_labels:
            return None

        rows = rows[: len(all_labels)]
        name_header = "被投资单位名称"
        bound_headers = [name_header] + headers
        structured_rows: list[dict] = []

        for row_index, (label, row) in enumerate(zip(all_labels, rows), start=1):
            cleaned_cells = {
                header: self._clean_bound_value(str(row.get("cells", {}).get(header, "-")))
                for header in headers
            }
            cells = {name_header: label, **cleaned_cells}
            structured_rows.append(
                {
                    "row_index": row_index,
                    "entity_name": label,
                    "cells": cells,
                    "values_ordered": [cells.get(header, "-") for header in bound_headers],
                }
            )

        table_title = table_payload.get("table_title", "")
        table_text = self._build_merged_table_text(table_title, bound_headers, structured_rows)
        meta = dict(table_payload.get("meta", {}))
        meta.update(
            {
                "row_count": len(structured_rows),
                "entity_examples": label_lines[:4],
                "bound_from_following_label_list": True,
                "summary_labels": summary_lines,
            }
        )

        return {
            "text": table_text,
            "table_title": table_title,
            "headers": bound_headers,
            "structured_rows": structured_rows,
            "meta": meta,
        }

    def _looks_like_label_table(self, payload: dict) -> bool:
        headers = payload.get("headers", [])
        rows = payload.get("structured_rows", [])
        if len(headers) != 1 or len(rows) < 3:
            return False
        return any(keyword in headers[0] for keyword in ("项目", "名称", "科目"))

    def _looks_like_numeric_table(self, matrix: list[list[str]]) -> bool:
        if len(matrix) < 3:
            return False
        header_row = matrix[0]
        if len(header_row) < 2:
            return False
        numeric_row_count = 0
        for row in matrix[1:]:
            if sum(1 for cell in row if self._cell_has_number(cell)) >= 2:
                numeric_row_count += 1
        return numeric_row_count >= 2

    def _parse_html_table_matrix(self, body: str) -> list[list[str]]:
        if not body:
            return []

        row_pattern = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
        cell_pattern = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
        tag_pattern = re.compile(r"<[^>]+>")
        break_pattern = re.compile(r"<br\s*/?>", re.IGNORECASE)

        matrix: list[list[str]] = []
        for row_html in row_pattern.findall(body):
            raw_cells = cell_pattern.findall(row_html)
            if not raw_cells:
                continue
            row: list[str] = []
            for raw_cell in raw_cells:
                cleaned = break_pattern.sub(" ", raw_cell)
                cleaned = tag_pattern.sub(" ", cleaned)
                cleaned = html.unescape(cleaned).replace("\xa0", " ")
                cleaned = cleaned.replace("\r", " ").replace("\n", " ")
                if len(raw_cells) == 1:
                    split_cells = [part.strip() for part in re.split(r"\s{2,}", cleaned) if part.strip()]
                    if len(split_cells) == 1:
                        split_cells = self._split_dense_header_line(split_cells[0])
                    if len(split_cells) > 1:
                        row.extend(split_cells)
                        continue
                cleaned = re.sub(r"\s+", " ", cleaned).strip()
                row.append(cleaned)
            if any(cell for cell in row):
                matrix.append(row)
        return matrix

    def _split_dense_header_line(self, text: str) -> list[str]:
        buckets = ["即期偿还", "3个月内", "3个月至1年", "1至5年", "5年以上", "无期限", "合计"]
        positions: list[tuple[int, str]] = []
        for bucket in buckets:
            index = text.find(bucket)
            if index >= 0:
                positions.append((index, bucket))
        if len(positions) < 2:
            return [re.sub(r"\s+", " ", text).strip()]
        positions.sort()
        return [bucket for _, bucket in positions]

    def _extract_numeric_rows_from_matrix(self, matrix: list[list[str]]) -> list[list[str]]:
        numeric_rows: list[list[str]] = []
        split_groups: list[list[str]] = []
        first_split_group: list[str] | None = None

        for row in matrix[1:]:
            compact = [cell.strip() for cell in row if cell.strip()]
            if not compact:
                continue

            numeric_tokens = self._extract_numeric_tokens(" ".join(compact))
            if len(compact) == 1 and len(numeric_tokens) >= 10:
                group_size = 5
                split_groups = [
                    numeric_tokens[index : index + group_size]
                    for index in range(0, len(numeric_tokens), group_size)
                    if len(numeric_tokens[index : index + group_size]) == group_size
                ]
                if split_groups:
                    first_split_group = split_groups[0]
                    numeric_rows.extend(split_groups)
                continue

            if first_split_group is not None and compact == first_split_group:
                first_split_group = None
                continue

            if sum(1 for cell in compact if self._cell_has_number(cell)) >= 1:
                numeric_rows.append(compact)

        return numeric_rows

    def _map_numeric_values_to_headers(self, headers: list[str], values: list[str]) -> dict[str, str]:
        cleaned_values = [value.strip() for value in values if value.strip() and value.strip() not in {"=", "--"}]
        if not cleaned_values:
            return {}

        if len(cleaned_values) == len(headers):
            return {header: value for header, value in zip(headers, cleaned_values)}

        if len(cleaned_values) == 1:
            return {headers[-1]: cleaned_values[0]}

        mapping = {headers[-1]: cleaned_values[-1]}
        for header, value in zip(headers[:-1], cleaned_values[:-1]):
            mapping[header] = value
        return mapping

    def _build_merged_table_text(self, table_title: str, headers: list[str], structured_rows: list[dict]) -> str:
        lines = [table_title, TABLE_BLOCK_PREFIX, " | ".join(headers)]
        for row in structured_rows:
            lines.append(" | ".join(row["cells"].get(header, "-") for header in headers))
        return "\n".join(lines)

    def _extract_candidate_labels_from_text(self, text: str) -> list[str]:
        lines = [normalize_text_block(line) for line in text.splitlines()]
        return [line for line in lines if line]

    def _looks_like_entity_label_list(self, lines: list[str]) -> bool:
        if len(lines) < 3:
            return False
        valid_lines = 0
        for line in lines:
            compact = "".join(line.split())
            if not compact:
                continue
            if re.search(r"\d", compact):
                continue
            if compact in {"小计", "合计", "账面价值"}:
                continue
            valid_lines += 1
        return valid_lines >= max(3, len(lines) - 1)

    def _extract_summary_labels_from_text(self, text: str) -> list[str]:
        compact = "".join(text.split())
        labels: list[str] = []
        if "小计" in compact:
            labels.append("小计")
        if "合计" in compact:
            labels.append("合计")
        return labels

    def _looks_like_repeated_value_header_row(self, row: dict, headers: list[str]) -> bool:
        cells = row.get("cells", {})
        values = [str(cells.get(header, "")).strip() for header in headers]
        if not values:
            return False
        header_keywords = {"账面价值", "本年增加", "本年减少", "本期增加", "本期减少"}
        non_placeholder = [value for value in values if value and value not in {"-", "|"}]
        if not non_placeholder:
            return False
        if any(re.search(r"\d", value) for value in non_placeholder):
            return False
        normalized_values = [value.strip("|").strip() for value in non_placeholder]
        return all(value in header_keywords for value in normalized_values)

    def _clean_bound_value(self, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value).strip()
        cleaned = cleaned.strip("|").strip()
        if cleaned in {"", "|", "=", "“", "”"}:
            return "-"
        if cleaned == "1":
            return "-"
        return cleaned

    def _normalize_structured_lines(self, raw_value: object) -> list[str]:
        if isinstance(raw_value, str):
            values = [raw_value]
        elif isinstance(raw_value, list):
            values = [str(item) for item in raw_value]
        else:
            values = []

        lines: list[str] = []
        for value in values:
            normalized = normalize_text_block(value)
            if normalized:
                lines.append(normalized)
        return lines

    def _build_signature(self, text: str) -> str:
        return "".join(text.split())

    def _extract_pypdf_line_blocks(self, pypdf_text: str) -> list[str]:
        lines = [normalize_text_block(line) for line in pypdf_text.splitlines()]
        logical_lines = self._merge_pypdf_logical_lines(lines)
        extracted: list[str] = []
        active_headers: list[str] = []

        for line in logical_lines:
            if not line or self._should_skip_text_block(line):
                continue

            header_fields = self._extract_pypdf_row_headers(line)
            if header_fields:
                active_headers = header_fields
                extracted.append(line)
                continue

            structured_row_text = self._build_pypdf_structured_row_text(line, active_headers)
            if structured_row_text:
                extracted.append(structured_row_text)
                continue

            if self._looks_like_title_line(line) or self._looks_like_numeric_row(line):
                extracted.append(line)

        return extracted

    def _infer_pypdf_line_block_type(self, line_text: str) -> str:
        if line_text.startswith("[source=pdf] [type=text_row]"):
            return "text_row"
        return "text"

    def _merge_pypdf_logical_lines(self, lines: list[str]) -> list[str]:
        merged: list[str] = []
        index = 0

        while index < len(lines):
            current = lines[index].strip()
            if not current:
                index += 1
                continue

            while index + 1 < len(lines):
                next_line = lines[index + 1].strip()
                if not next_line or not self._should_join_pypdf_lines(current, next_line):
                    break
                current = normalize_text_block(f"{current} {next_line}")
                index += 1

            merged.append(current)
            index += 1

        return merged

    def _should_join_pypdf_lines(self, current: str, next_line: str) -> bool:
        if not current or not next_line:
            return False

        current_has_number = bool(re.search(r"\d", current))
        next_has_number = bool(re.search(r"\d", next_line))
        next_is_placeholder = next_line in {"-", "=", "|"}

        if current_has_number and next_is_placeholder:
            return True

        if current_has_number:
            return False

        if next_has_number:
            return True

        continuation_prefixes = (
            "(",
            "（",
            "公司",
            "有限",
            "Limited",
            "Fund",
            "Debt",
            "Investment",
            "L.P.",
            "LP",
            "LLC",
        )
        return next_line.startswith(continuation_prefixes)

    def _extract_pypdf_row_headers(self, line: str) -> list[str]:
        normalized = " ".join(line.split())
        pattern = re.compile(
            r"^(被投资单位名称)\s+(.+?)\s+(本年增加|本期增加)\s+(本年减少|本期减少)\s+(.+?)\s+(减值准备)$"
        )
        match = pattern.match(normalized)
        if not match:
            return []

        return [
            match.group(1),
            match.group(2),
            match.group(3),
            match.group(4),
            match.group(5),
            match.group(6),
        ]

    def _build_pypdf_structured_row_text(self, line: str, headers: list[str]) -> str:
        if len(headers) != 6:
            return ""

        entity_name, values = self._extract_entity_and_trailing_values(line, value_count=5)
        if not entity_name or len(values) != 5:
            return ""
        entity_name = self._clean_pypdf_entity_name(entity_name)
        if not entity_name or self._is_summary_entity(entity_name):
            return ""

        cells = {
            headers[0]: entity_name,
            headers[1]: values[0],
            headers[2]: values[1],
            headers[3]: values[2],
            headers[4]: values[3],
            headers[5]: values[4],
        }
        parts = [f"{header}：{cells[header]}" for header in headers]
        return f"[source=pdf] [type=text_row] {'，'.join(parts)}。"

    def _extract_entity_and_trailing_values(self, line: str, value_count: int) -> tuple[str, list[str]]:
        token_pattern = re.compile(r"\(?-?\d[\d,，]*(?:\.\d+)?\)?|-")
        matches = list(token_pattern.finditer(line))
        if len(matches) < value_count:
            return "", []

        value_matches = matches[-value_count:]
        entity = normalize_text_block(line[: value_matches[0].start()])
        if not entity:
            return "", []

        values = [self._clean_bound_value(match.group(0).replace("，", ",")) for match in value_matches]
        if all(value == "-" for value in values):
            return "", []
        return entity, values

    def _clean_pypdf_entity_name(self, entity: str) -> str:
        cleaned = normalize_text_block(entity)
        cleaned = re.sub(r"^(联营企业：|合营企业：)\s*", "", cleaned)
        cleaned = re.sub(r"^被投资单位名称\s*", "", cleaned)
        cleaned = re.sub(r"^账面价值\s*账面价值\s*", "", cleaned)
        return normalize_text_block(cleaned)

    def _is_summary_entity(self, entity: str) -> bool:
        compact = "".join(entity.split())
        if compact in {"小计", "合计"}:
            return True
        if "小计" in compact or "合计" in compact:
            return True
        return False

    def _should_skip_text_block(self, text: str) -> bool:
        compact = "".join(text.split())
        if not compact:
            return True
        if re.fullmatch(r"第\d+页", compact):
            return True
        if compact in {"项目", "小计", "合计"}:
            return True
        if len(compact) <= 2 and not self._looks_like_title_line(text):
            return True
        if ("财务报表" in text or "半年度报告" in text) and "第" not in text:
            return True
        return False

    def _looks_like_title_line(self, text: str) -> bool:
        normalized = " ".join(text.split())
        return bool(re.match(r"^\d+\s+[^\d\s][^|]{1,30}$", normalized))

    def _looks_like_numeric_row(self, text: str) -> bool:
        return any(char.isdigit() for char in text) and any("\u4e00" <= char <= "\u9fff" for char in text)

    def _extract_numeric_tokens(self, text: str) -> list[str]:
        return re.findall(r"\(?-?\d[\d,]*(?:\.\d+)?\)?", text)

    def _cell_has_number(self, text: str) -> bool:
        return bool(re.search(r"\d", text))
