import html
import re

from app.ingest.models import ParsedBlock, ParsedPage


TABLE_BLOCK_PREFIX = "表格内容："
PLACEHOLDER_TEXT = "未提取到文本，可能是扫描件，建议启用 OCR。"
IMAGE_LINE_PATTERN = re.compile(r"^\s*!\[[^\]]*\]\([^)]+\)\s*$", re.MULTILINE)
HTML_TABLE_PATTERN = re.compile(r"<table\b.*?</table>", re.IGNORECASE | re.DOTALL)
HTML_ROW_PATTERN = re.compile(r"<tr\b[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
HTML_CELL_PATTERN = re.compile(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", re.IGNORECASE | re.DOTALL)
HTML_BREAK_PATTERN = re.compile(r"<br\s*/?>", re.IGNORECASE)
HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
MARKDOWN_SEPARATOR_PATTERN = re.compile(r"^\s*\|?[\s:-]+\|[\s|:-]*$")
NUMERIC_CELL_PATTERN = re.compile(r"[\d.,:%/()+-]+")
PURE_NUMERIC_CELL_PATTERN = re.compile(r"^[\d.,:%/()+-]+$")


def split_markdown_pages(markdown: str) -> list[ParsedPage]:
    """Split markdown by page headings and build structured blocks."""
    normalized = markdown.replace("\r\n", "\n")
    parts = normalized.split("\n# ")
    pages: list[ParsedPage] = []

    for index, part in enumerate(parts, start=1):
        text = part
        if index > 1:
            text = f"# {part}"
        lines = [line.rstrip() for line in text.splitlines()]
        if lines and lines[0].startswith("# "):
            body = "\n".join(lines[1:]).strip()
        else:
            body = text.strip()
        page_text = body or "该页未提取到正文。"
        pages.append(
            ParsedPage(
                page_no=index,
                text=page_text,
                blocks=build_blocks_from_page(index, page_text),
            )
        )

    return pages or [ParsedPage(page_no=1, text="该文档未提取到正文。", blocks=[])]


def build_blocks_from_page(page_no: int, page_text: str) -> list[ParsedBlock]:
    """Split a page into structured text/table blocks."""
    raw_blocks = split_page_blocks(page_text)
    blocks: list[ParsedBlock] = []
    section_title = f"第 {page_no} 页"

    for index, block in enumerate(raw_blocks, start=1):
        is_table = is_table_block(block)
        block_type = "table" if is_table else "text"
        normalized_text = normalize_table_block(block) if is_table else normalize_text_block(block)
        if not normalized_text:
            continue

        table_title = ""
        table_headers: list[str] = []
        table_rows_structured: list[dict] = []
        table_meta: dict = {}
        rows = [line.strip() for line in normalized_text.splitlines() if line.strip()] if is_table else []

        if is_table:
            payload = parse_table_block_to_structured_payload(normalized_text, section_title)
            table_title = payload["table_title"]
            table_headers = payload["headers"]
            table_rows_structured = payload["structured_rows"]
            table_meta = payload["meta"]

        blocks.append(
            ParsedBlock(
                block_id=f"p{page_no}-b{index}",
                page_no=page_no,
                block_type=block_type,
                text=normalized_text,
                section_title=section_title,
                is_table=is_table,
                rows=rows,
                table_title=table_title,
                table_headers=table_headers,
                table_rows_structured=table_rows_structured,
                table_meta=table_meta,
            )
        )

    if not blocks:
        blocks.append(
            ParsedBlock(
                block_id=f"p{page_no}-b1",
                page_no=page_no,
                block_type="text",
                text=page_text.strip() or PLACEHOLDER_TEXT,
                section_title=section_title,
            )
        )

    return blocks


def detect_pdf_type_from_pages(pages: list[ParsedPage]) -> tuple[str, dict]:
    """Detect whether the PDF behaves like text or a scan."""
    min_effective_page_chars = 30
    min_total_chars_for_text_pdf = 60
    min_average_chars_for_text_pdf = 20
    min_effective_page_ratio_for_text_pdf = 0.6
    low_quality_symbol_ratio = 0.6

    page_metrics = []
    total_chars = 0
    effective_pages = 0
    low_quality_pages = 0

    for page in pages:
        cleaned_text = normalize_page_text(page.text)
        char_count = len(cleaned_text)
        visible_chars = sum(1 for char in cleaned_text if not char.isspace())
        symbol_chars = sum(
            1
            for char in cleaned_text
            if not char.isspace() and not char.isalnum() and not is_cjk(char)
        )
        symbol_ratio = round(symbol_chars / visible_chars, 4) if visible_chars else 0.0
        is_effective = char_count >= min_effective_page_chars
        if is_effective:
            effective_pages += 1
        if visible_chars and symbol_ratio >= low_quality_symbol_ratio:
            low_quality_pages += 1

        total_chars += char_count
        page_metrics.append(
            {
                "page_no": page.page_no,
                "char_count": char_count,
                "symbol_ratio": symbol_ratio,
                "is_effective": is_effective,
            }
        )

    total_pages = len(pages)
    avg_chars = round(total_chars / total_pages, 2) if total_pages else 0.0
    effective_ratio = round(effective_pages / total_pages, 4) if total_pages else 0.0

    pdf_type = "text"
    reason = "文本提取质量满足阈值。"
    if effective_pages == 0:
        pdf_type = "scan_like"
        reason = "未提取到有效文本页，疑似扫描件。"
    elif total_chars < min_total_chars_for_text_pdf:
        pdf_type = "scan_like"
        reason = "总提取字符数过少，疑似扫描件。"
    elif avg_chars < min_average_chars_for_text_pdf:
        pdf_type = "scan_like"
        reason = "平均每页可提取字符数过少，疑似扫描件。"
    elif effective_ratio < min_effective_page_ratio_for_text_pdf:
        pdf_type = "scan_like"
        reason = "有效文本页占比偏低，疑似扫描件。"
    elif low_quality_pages >= max(1, total_pages // 2):
        pdf_type = "scan_like"
        reason = "多页文本噪声较高，疑似扫描件。"

    return (
        pdf_type,
        {
            "reason": reason,
            "total_pages": total_pages,
            "total_chars": total_chars,
            "average_chars_per_page": avg_chars,
            "effective_pages": effective_pages,
            "effective_page_ratio": effective_ratio,
            "low_quality_pages": low_quality_pages,
            "page_metrics": page_metrics,
        },
    )


def is_table_block(content: str) -> bool:
    """Detect whether the content block behaves like a table."""
    if TABLE_BLOCK_PREFIX in content:
        return True
    if is_html_table_block(content):
        return True

    lines = [line.strip() for line in content.splitlines() if line.strip()]
    if len(lines) < 2:
        return False

    if is_markdown_table(lines):
        return True
    if is_tab_separated_table(lines):
        return True
    return is_space_aligned_table(lines)


def normalize_table_block(content: str) -> str:
    """Normalize a table into a stable intermediate text form."""
    if TABLE_BLOCK_PREFIX in content:
        return _normalize_prefixed_table_block(content)

    if is_html_table_block(content):
        rows = []
        for row_html in HTML_ROW_PATTERN.findall(content):
            cells = [normalize_html_cell(cell) for cell in HTML_CELL_PATTERN.findall(row_html)]
            cells = [cell for cell in cells if cell]
            if cells:
                rows.append(" | ".join(cells))
        return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows) if rows else TABLE_BLOCK_PREFIX

    lines = [line.strip() for line in content.splitlines() if line.strip()]

    if is_markdown_table(lines):
        rows = []
        for line in lines:
            if MARKDOWN_SEPARATOR_PATTERN.match(line):
                continue
            cells = [normalize_empty_cell(cell) for cell in line.strip("|").split("|")]
            rows.append(" | ".join(cells))
        return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows)

    if is_tab_separated_table(lines):
        rows = [" | ".join(normalize_empty_cell(cell) for cell in line.split("\t") if cell.strip()) for line in lines]
        return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows)

    rows = [" | ".join(split_space_columns(line)) for line in lines]
    return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows)


def parse_table_block_to_structured_payload(block_text: str, section_title: str) -> dict:
    lines = [line.strip() for line in block_text.splitlines() if line.strip()]
    if TABLE_BLOCK_PREFIX in lines:
        prefix_index = lines.index(TABLE_BLOCK_PREFIX)
        caption_lines = lines[:prefix_index]
        table_lines = lines[prefix_index + 1 :]
        footer_lines = []
    else:
        caption_lines = []
        table_lines = lines
        footer_lines = []

    matrix = parse_table_block_to_matrix(table_lines)
    headers = extract_table_headers(matrix)
    data_rows = extract_table_data_rows(matrix)
    structured_rows = build_structured_table_rows(headers, data_rows)
    table_title = extract_table_title(block_text, section_title, caption_lines)
    entity_examples = [row.get("entity_name", "") for row in structured_rows if row.get("entity_name")][:4]

    return {
        "table_title": table_title,
        "headers": headers,
        "structured_rows": structured_rows,
        "meta": {
            "caption_lines": caption_lines,
            "footer_lines": footer_lines,
            "raw_table_lines": table_lines,
            "row_count": len(structured_rows),
            "entity_examples": entity_examples,
        },
    }


def extract_table_title(block_text: str, section_title: str, caption_lines: list[str] | None = None) -> str:
    lines = caption_lines if caption_lines is not None else [line.strip() for line in block_text.splitlines() if line.strip()]
    cleaned = [line for line in lines if line and line != TABLE_BLOCK_PREFIX]
    for line in reversed(cleaned):
        compact = re.sub(r"\s+", " ", line).strip()
        if compact and compact != TABLE_BLOCK_PREFIX and len(compact) <= 80:
            return compact
    return section_title


def parse_table_block_to_matrix(table_lines: list[str]) -> list[list[str]]:
    matrix: list[list[str]] = []
    for line in table_lines:
        if not line or line == TABLE_BLOCK_PREFIX:
            continue
        cells = _split_table_line(line)
        if any(cell != "-" for cell in cells):
            matrix.append(cells)
    return matrix


def extract_table_headers(matrix: list[list[str]]) -> list[str]:
    if not matrix:
        return []
    header_row = matrix[0]
    return [normalize_header_name(cell) or f"列{index + 1}" for index, cell in enumerate(header_row)]


def extract_table_data_rows(matrix: list[list[str]]) -> list[list[str]]:
    if len(matrix) <= 1:
        return []
    return matrix[1:]


def build_structured_table_rows(headers: list[str], rows: list[list[str]]) -> list[dict]:
    structured_rows: list[dict] = []
    for row_index, row in enumerate(rows, start=1):
        normalized_row = [normalize_empty_cell(cell) for cell in row]
        padded = normalized_row + ["-"] * max(0, len(headers) - len(normalized_row))
        cells = {header: padded[index] for index, header in enumerate(headers)}
        entity_name = infer_row_entity_name(cells, headers)
        structured_rows.append(
            {
                "row_index": row_index,
                "entity_name": entity_name,
                "cells": cells,
                "values_ordered": padded[: len(headers)],
            }
        )
    return structured_rows


def infer_row_entity_name(row_data: dict, headers: list[str]) -> str:
    preferred_keywords = ("名称", "项目", "单位", "公司", "商品", "科目", "类型", "name", "item")
    for header in headers:
        header_lower = header.lower()
        if any(keyword in header or keyword in header_lower for keyword in preferred_keywords):
            value = normalize_empty_cell(str(row_data.get(header, "")))
            if value and value != "-":
                return value
    for header in headers:
        value = normalize_empty_cell(str(row_data.get(header, "")))
        if value and value != "-" and not PURE_NUMERIC_CELL_PATTERN.fullmatch(value):
            return value
    return normalize_empty_cell(str(row_data.get(headers[0], ""))) if headers else ""


def normalize_empty_cell(value: str) -> str:
    cleaned = re.sub(r"\s+", " ", value).strip()
    if cleaned in {"", "--", "---", "——", "N/A", "n/a", "null", "None"}:
        return "-"
    return cleaned


def normalize_header_name(header: str) -> str:
    return re.sub(r"\s+", " ", header).strip(" ：:")


def build_table_tag_prefix(layer: str, table_id: str, table_title: str, page_no: int, extra: dict | None = None) -> str:
    parts = [
        "[source=pdf]",
        f"[type={layer}]",
        f"[table_id={table_id}]",
        f"[title={table_title}]",
        f"[page={page_no}]",
    ]
    for key, value in (extra or {}).items():
        parts.append(f"[{key}={value}]")
    return " ".join(parts)


def build_table_summary_text(table_id: str, table_title: str, headers: list[str], entity_examples: list[str], page_no: int) -> str:
    prefix = build_table_tag_prefix("table_summary", table_id, table_title, page_no)
    header_text = "、".join(header for header in headers if header) or "未识别到字段"
    example_text = "、".join(entity_examples) if entity_examples else "未识别到代表性对象"
    return "\n".join(
        [
            prefix,
            f"这是一张表格，标题为：{table_title}。",
            f"表格字段包括：{header_text}。",
            f"表格中的代表性对象包括：{example_text}。",
        ]
    )


def build_table_row_text(table_id: str, table_title: str, row_index: int, row_data: dict, entity_name: str, page_no: int) -> str:
    prefix = build_table_tag_prefix(
        "table_row",
        table_id,
        table_title,
        page_no,
        {"row": row_index, "entity": entity_name or f"row_{row_index}"},
    )
    sentence = "，".join(f"{header}：{value}" for header, value in row_data.items())
    return "\n".join([prefix, sentence + "。"])


def build_table_group_text(table_id: str, table_title: str, headers: list[str], group_rows: list[dict], group_index: int, page_no: int) -> str:
    prefix = build_table_tag_prefix(
        "table_group",
        table_id,
        table_title,
        page_no,
        {"group": group_index, "rows": f"{group_rows[0]['row_index']}-{group_rows[-1]['row_index']}"},
    )
    header_text = "、".join(header for header in headers if header) or "未识别到字段"
    row_texts = []
    for row in group_rows:
        row_texts.append("，".join(f"{header}：{value}" for header, value in row["cells"].items()) + "。")
    return "\n".join([prefix, f"表格字段包括：{header_text}。", *row_texts])


def split_page_blocks(page_text: str) -> list[str]:
    """Split HTML tables first, then split normal paragraphs."""
    blocks: list[str] = []
    last_end = 0

    for match in HTML_TABLE_PATTERN.finditer(page_text):
        prefix = page_text[last_end:match.start()]
        blocks.extend(split_plain_blocks(prefix))
        blocks.append(match.group(0).strip())
        last_end = match.end()

    suffix = page_text[last_end:]
    blocks.extend(split_plain_blocks(suffix))
    return [block for block in blocks if block.strip()]


def split_plain_blocks(text: str) -> list[str]:
    return [block.strip() for block in re.split(r"\n\s*\n", text) if block.strip()]


def normalize_text_block(content: str) -> str:
    """Remove image placeholders and keep useful text."""
    filtered_lines = []
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or IMAGE_LINE_PATTERN.fullmatch(stripped):
            continue
        filtered_lines.append(stripped)
    return "\n".join(filtered_lines).strip()


def is_html_table_block(content: str) -> bool:
    return bool(HTML_TABLE_PATTERN.search(content))


def is_markdown_table(lines: list[str]) -> bool:
    pipe_lines = [line for line in lines if line.count("|") >= 2]
    if len(pipe_lines) < 2:
        return False
    if any(MARKDOWN_SEPARATOR_PATTERN.match(line) for line in lines[1:]):
        return True
    return len(pipe_lines) == len(lines)


def is_tab_separated_table(lines: list[str]) -> bool:
    tab_lines = [line for line in lines if "\t" in line]
    if len(tab_lines) < 2:
        return False
    column_counts = [len([cell for cell in line.split("\t") if cell.strip()]) for line in tab_lines]
    return min(column_counts) >= 2 and max(column_counts) - min(column_counts) <= 1


def is_space_aligned_table(lines: list[str]) -> bool:
    split_lines = [split_space_columns(line) for line in lines]
    valid_lines = [columns for columns in split_lines if len(columns) >= 2]
    if len(valid_lines) < 2:
        return False

    column_counts = [len(columns) for columns in valid_lines]
    if max(column_counts) - min(column_counts) > 1:
        return False

    numeric_like_cells = sum(
        1
        for columns in valid_lines
        for cell in columns
        if NUMERIC_CELL_PATTERN.search(cell)
    )
    return numeric_like_cells >= 1 or len(valid_lines) >= 3


def split_space_columns(line: str) -> list[str]:
    parts = [cell.strip() for cell in re.split(r"\s{2,}", line) if cell.strip()]
    return [normalize_empty_cell(part) for part in parts]


def normalize_page_text(text: str) -> str:
    placeholders = [
        "未提取到文本",
        "可能是扫描件",
        "建议启用 OCR",
        "该页未提取到正文",
        "该文档未提取到正文",
    ]
    normalized = text
    for placeholder in placeholders:
        normalized = normalized.replace(placeholder, "")
    normalized = IMAGE_LINE_PATTERN.sub(" ", normalized)
    normalized = HTML_BREAK_PATTERN.sub(" ", normalized)
    normalized = HTML_TAG_PATTERN.sub(" ", normalized)
    normalized = html.unescape(normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def normalize_html_cell(cell: str) -> str:
    cleaned = HTML_BREAK_PATTERN.sub(" ", cell)
    cleaned = HTML_TAG_PATTERN.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def is_cjk(char: str) -> bool:
    return "\u4e00" <= char <= "\u9fff"


def _normalize_prefixed_table_block(content: str) -> str:
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    prefix_index = lines.index(TABLE_BLOCK_PREFIX)
    caption_lines = lines[:prefix_index]
    table_lines = lines[prefix_index + 1 :]

    normalized_rows = []
    for line in table_lines:
        if not line:
            continue
        if " | " in line:
            normalized_rows.append(" | ".join(_split_table_line(line)))
        elif "\t" in line:
            normalized_rows.append(" | ".join(normalize_empty_cell(cell) for cell in line.split("\t") if cell.strip()))
        else:
            normalized_rows.append(" | ".join(split_space_columns(line)))

    parts = [*caption_lines, TABLE_BLOCK_PREFIX]
    parts.extend(row for row in normalized_rows if row and row != "-")
    return "\n".join(parts).strip()


def _split_table_line(line: str) -> list[str]:
    if " | " in line:
        cells = [normalize_empty_cell(cell) for cell in line.split(" | ")]
    elif line.count("|") >= 2:
        cells = [normalize_empty_cell(cell) for cell in line.strip("|").split("|")]
    elif "\t" in line:
        cells = [normalize_empty_cell(cell) for cell in line.split("\t") if cell.strip()]
    else:
        cells = split_space_columns(line)
    return [cell for cell in cells if cell]
