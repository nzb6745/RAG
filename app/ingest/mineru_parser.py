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
            block_payloads: list[dict] = []
            seen_signatures: set[str] = set()

            def add_payload(text: str, block_type: str, is_table: bool) -> None:
                normalized = text.strip()
                if not normalized:
                    return
                signature = self._build_signature(normalized)
                if signature in seen_signatures:
                    return
                seen_signatures.add(signature)
                block_payloads.append(
                    {
                        "text": normalized,
                        "block_type": block_type,
                        "is_table": is_table,
                    }
                )

            for item in items_by_page.get(page_no, []):
                item_type = item.get("type", "")
                if item_type == "table":
                    table_text = self._build_structured_table_text(item)
                    add_payload(table_text, "table", True)
                    continue

                if item_type not in {"text", "discarded"}:
                    continue

                text = normalize_text_block(str(item.get("text", "")))
                if self._should_skip_text_block(text):
                    continue
                add_payload(text, "text", False)

            pypdf_text = pypdf_page_texts.get(page_no, "")
            if pypdf_text:
                for block in build_blocks_from_page(page_no, pypdf_text):
                    if not block.is_table and self._should_skip_text_block(block.text):
                        continue
                    add_payload(block.text, block.block_type, block.is_table)
                for line_text in self._extract_pypdf_line_blocks(pypdf_text):
                    add_payload(line_text, "text", False)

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
                        section_title=f"第 {page_no} 页",
                        is_table=is_table,
                        rows=rows,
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
                        section_title=f"第 {page_no} 页",
                        is_table=False,
                    )
                ]

            page_text = "\n\n".join(block.text for block in blocks if block.text).strip() or PLACEHOLDER_TEXT
            pages.append(ParsedPage(page_no=page_no, text=page_text, blocks=blocks))

        return pages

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
        extracted: list[str] = []
        for line in lines:
            if not line or self._should_skip_text_block(line):
                continue
            if self._looks_like_title_line(line) or self._looks_like_numeric_row(line):
                extracted.append(line)
        return extracted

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
