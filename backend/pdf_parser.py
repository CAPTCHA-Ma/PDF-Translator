"""
PDF text extraction for academic papers.
Handles multi-column layouts, filters headers/footers, cleans text artifacts.
Also supports block-level extraction with position data for overlay mode.
"""

import re
import fitz  # PyMuPDF


def extract_blocks_with_positions(filepath: str) -> list[dict]:
    """Extract text blocks with positions from each page.

    Returns list of dicts:
        [{page: 0, width, height, blocks: [{index, x0, y0, x1, y1, text}]}]
    """
    from backend.pdf_overlay import extract_blocks_per_page
    return extract_blocks_per_page(filepath)

import re
import fitz  # PyMuPDF


def extract_text_from_pdf(filepath: str) -> list[str]:
    """Extract text from a PDF and return a list of paragraphs in reading order."""
    doc = fitz.open(filepath)
    all_paragraphs = []

    for page_num, page in enumerate(doc):
        blocks = page.get_text("blocks")
        # blocks: (x0, y0, x1, y1, text, block_no, block_type)
        text_blocks = [b for b in blocks if b[6] == 0 and b[4].strip()]

        if not text_blocks:
            continue

        page_height = page.rect.height
        page_width = page.rect.width

        # --- Detect layout ---
        columns = detect_columns(text_blocks, page_width)

        # --- Filter header/footer blocks ---
        body_blocks = filter_header_footer(text_blocks, page_height)

        # --- Sort blocks by reading order ---
        sorted_blocks = sort_blocks_reading_order(body_blocks, columns)

        # --- Extract and clean text ---
        for block in sorted_blocks:
            text = clean_block_text(block[4])
            paragraphs = split_into_paragraphs(text)
            all_paragraphs.extend(paragraphs)

    doc.close()
    return all_paragraphs


def detect_columns(blocks: list, page_width: float) -> int:
    """Detect if page has 2-column layout by checking horizontal gaps."""
    if len(blocks) < 3:
        return 1

    centers = [(b[0] + b[2]) / 2 for b in blocks]
    midline = page_width / 2

    left_count = sum(1 for c in centers if c < midline)
    right_count = sum(1 for c in centers if c > midline)

    # If significant blocks on both sides, it's two-column
    if left_count > 1 and right_count > 1:
        ratio = min(left_count, right_count) / max(left_count, right_count)
        if ratio > 0.3:
            return 2
    return 1


def filter_header_footer(blocks: list, page_height: float) -> list:
    """Remove blocks that are likely headers or footers."""
    header_threshold = page_height * 0.12
    footer_threshold = page_height * 0.88

    kept = []
    for b in blocks:
        y0, y1 = b[1], b[3]
        # Skip if entirely in header or footer zone
        if y1 < header_threshold or y0 > footer_threshold:
            continue
        kept.append(b)
    return kept


def sort_blocks_reading_order(blocks: list, num_columns: int) -> list:
    """Sort text blocks in natural reading order."""
    if num_columns == 1:
        return sorted(blocks, key=lambda b: (b[1], b[0]))

    page_width = max(b[2] for b in blocks) if blocks else 600
    midline = page_width / 2

    left_blocks = [b for b in blocks if (b[0] + b[2]) / 2 < midline]
    right_blocks = [b for b in blocks if (b[0] + b[2]) / 2 >= midline]

    left_blocks.sort(key=lambda b: b[1])
    right_blocks.sort(key=lambda b: b[1])

    # Interleave: group blocks at similar y positions
    result = []
    i, j = 0, 0
    while i < len(left_blocks) and j < len(right_blocks):
        if left_blocks[i][1] < right_blocks[j][1]:
            result.append(left_blocks[i])
            i += 1
            # Merge nearby right-column blocks
            while j < len(right_blocks) and right_blocks[j][1] <= left_blocks[i - 1][3]:
                result.append(right_blocks[j])
                j += 1
        else:
            result.append(right_blocks[j])
            j += 1
            while i < len(left_blocks) and left_blocks[i][1] <= right_blocks[j - 1][3]:
                result.append(left_blocks[i])
                i += 1

    result.extend(left_blocks[i:])
    result.extend(right_blocks[j:])
    return result


def clean_block_text(text: str) -> str:
    """Clean extracted text: dehyphenate, normalize spaces, remove garbage."""
    # Remove hyphenation at line breaks: "break-\ning" -> "breaking"
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)

    # Normalize whitespace
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r" *\n *", "\n", text)

    return text.strip()


def split_into_paragraphs(text: str) -> list[str]:
    """Split block text into paragraphs."""
    raw_paragraphs = re.split(r"\n\s*\n", text)
    result = []
    for para in raw_paragraphs:
        # Merge single line breaks within a paragraph
        para = re.sub(r"(?<!\n)\n(?!\n)", " ", para)
        para = para.strip()
        if para and len(para) > 10:  # Skip very short lines (fragments)
            result.append(para)
    return result
