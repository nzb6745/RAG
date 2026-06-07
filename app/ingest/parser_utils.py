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


def split_markdown_pages(markdown: str) -> list[ParsedPage]:
    """按 Markdown 一级标题拆分页内容，并同步构建结构化块。"""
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
    """把单页文本切成结构化块。"""
    raw_blocks = split_page_blocks(page_text)
    blocks: list[ParsedBlock] = []
    section_title = f"第 {page_no} 页"

    for index, block in enumerate(raw_blocks, start=1):
        is_table = is_table_block(block)
        block_type = "table" if is_table else "text"
        normalized_text = normalize_table_block(block) if is_table else normalize_text_block(block)
        if not normalized_text:
            continue
        rows = [line.strip() for line in normalized_text.splitlines() if line.strip()] if is_table else []
        blocks.append(
            ParsedBlock(
                block_id=f"p{page_no}-b{index}",
                page_no=page_no,
                block_type=block_type,
                text=normalized_text,
                section_title=section_title,
                is_table=is_table,
                rows=rows,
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
    """根据文本提取质量综合判断文本型 PDF 还是疑似扫描件。"""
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
    """根据结构模式判断表格块。"""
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
    """把表格块转换为更适合检索的文本。"""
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
            if re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", line):
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            rows.append(" | ".join(cell for cell in cells if cell))
        return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows)

    if is_tab_separated_table(lines):
        rows = [" | ".join(cell.strip() for cell in line.split("\t") if cell.strip()) for line in lines]
        return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows)

    rows = [" | ".join(split_space_columns(line)) for line in lines]
    return f"{TABLE_BLOCK_PREFIX}\n" + "\n".join(rows)


def split_page_blocks(page_text: str) -> list[str]:
    """优先把 HTML 表格单独切出，再处理普通段落。"""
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
    """去掉图片占位等无检索价值内容，保留正文。"""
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
    if any(re.match(r"^\s*\|?[\s:-]+\|[\s|:-]*$", line) for line in lines[1:]):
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

    line_count = len(valid_lines)
    numeric_like_cells = sum(
        1
        for columns in valid_lines
        for cell in columns
        if re.fullmatch(r"[\d.,:%/-]+", cell)
    )
    return numeric_like_cells >= 1 or line_count >= 3


def split_space_columns(line: str) -> list[str]:
    return [cell.strip() for cell in re.split(r"\s{2,}", line) if cell.strip()]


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
    return normalized.strip()


def normalize_html_cell(cell: str) -> str:
    cleaned = HTML_BREAK_PATTERN.sub(" ", cell)
    cleaned = HTML_TAG_PATTERN.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def is_cjk(char: str) -> bool:
    return "\u4e00" <= char <= "\u9fff"
