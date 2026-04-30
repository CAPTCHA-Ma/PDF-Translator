"""
PDF overlay engine — redact original English text and insert Chinese translations
in-place using image-based text rendering (PIL). Preserves all figures, tables,
equations, and layout. Text is wrapped to fit the original block width.
"""

import io
import re
import fitz
from PIL import Image, ImageDraw, ImageFont

FONT_PATHS = [
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
]
_font_cache = {}


def _get_font(size: int) -> ImageFont.FreeTypeFont:
    if size not in _font_cache:
        for fp in FONT_PATHS:
            try:
                _font_cache[size] = ImageFont.truetype(fp, size)
                break
            except Exception:
                continue
        else:
            _font_cache[size] = ImageFont.load_default()
    return _font_cache[size]


# ── Public API ─────────────────────────────────────────────────────────


def extract_blocks_per_page(filepath: str, *, merge: bool = True) -> list[dict]:
    """Extract text blocks with positions and font sizes from each page."""
    doc = fitz.open(filepath)
    pages_data = []

    for page_num, page in enumerate(doc):
        page_dict = page.get_text("dict")
        block_data = page_dict.get("blocks", [])
        text_blocks = []

        for b in block_data:
            if b.get("type") != 0 or "lines" not in b:
                continue

            lines = b["lines"]
            bbox = b["bbox"]

            all_text_parts = []
            font_sizes = []
            for line in lines:
                for span in line.get("spans", []):
                    all_text_parts.append(span["text"])
                    font_sizes.append(span["size"])

            text = _clean_block_text("".join(all_text_parts))
            if not text or len(text) < 2:
                continue

            font_sizes.sort()
            original_font_size = font_sizes[len(font_sizes) // 2] if font_sizes else 10

            text_blocks.append({
                "index": len(text_blocks),
                "x0": round(bbox[0], 1),
                "y0": round(bbox[1], 1),
                "x1": round(bbox[2], 1),
                "y1": round(bbox[3], 1),
                "text": text,
                "font_size": round(original_font_size, 1),
            })

        pages_data.append({
            "page": page_num,
            "width": page.rect.width,
            "height": page.rect.height,
            "blocks": text_blocks,
        })

    doc.close()
    _mark_references(pages_data)
    if merge:
        pages_data = [_merge_adjacent_blocks(pd) for pd in pages_data]
    return pages_data


# ── Reference-section detection ───────────────────────────────────────

_REF_HEADER_PATTERN = re.compile(
    r"^(R\s*E\s*F\s*E\s*R\s*E\s*N\s*C\s*E\s*S?|References?|REFERENCES?|Bibliography|BIBLIOGRAPHY)\s*$",
    re.IGNORECASE,
)

# Patterns that indicate a block is likely a real reference entry
_REF_ENTRY_PATTERNS = [
    re.compile(r"^\[\d+[\d,\-]*\]"),          # [1], [23], [1,2], [1-3]
    re.compile(r"^\d+\.\s"),                    # "1. Author..."
    re.compile(r"^[A-Z][a-z]+,\s+[A-Z]\.,?"),  # "Smith, J." or "Smith, J.,"
    re.compile(r"^[A-Z][a-z]+\s+[A-Z]\.\s"),   # "Smith J. ..."
    re.compile(r"^[A-Z][a-z]+,\s+[A-Z][a-z]+"),# "Smith, John"
]


def _find_reference_start(pages_data: list[dict]) -> tuple[int, int] | None:
    """Find the (page_idx, block_idx) where the reference section begins.

    Scans forward from the document midpoint; each candidate header must
    be followed by blocks that look like reference entries, otherwise the
    scan continues.
    """
    total_pages = len(pages_data)
    start_page = int(total_pages * 0.4)
    for pg_idx in range(start_page, total_pages):
        blocks = pages_data[pg_idx].get("blocks", [])
        for b in blocks:
            text = b.get("text", "").strip()
            if len(text) > 40:
                continue
            if _REF_HEADER_PATTERN.match(text):
                if _verify_reference_section(pages_data, pg_idx, b["index"]):
                    return (pg_idx, b["index"])
    return None


def _verify_reference_section(
    pages_data: list[dict], ref_pg: int, ref_bi: int, sample_count: int = 12
) -> bool:
    """Check whether blocks after the candidate header look like reference entries."""
    candidates = []
    for pg_idx in range(ref_pg, min(ref_pg + 3, len(pages_data))):
        for b in pages_data[pg_idx].get("blocks", []):
            if pg_idx == ref_pg and b["index"] <= ref_bi:
                continue
            text = b.get("text", "").strip()
            if text:
                candidates.append(text)
            if len(candidates) >= sample_count:
                break
        if len(candidates) >= sample_count:
            break

    if len(candidates) < 3:
        return False

    match_count = 0
    for text in candidates:
        for pat in _REF_ENTRY_PATTERNS:
            if pat.match(text):
                match_count += 1
                break

    return match_count >= 3 or (match_count / len(candidates) >= 0.3)


def _mark_references(pages_data: list[dict]) -> None:
    """Mark all blocks at or after the reference header as is_reference."""
    ref_start = _find_reference_start(pages_data)
    if ref_start is None:
        return
    ref_pg, ref_bi = ref_start
    for pg_idx, page_data in enumerate(pages_data):
        for b in page_data.get("blocks", []):
            if pg_idx > ref_pg or (pg_idx == ref_pg and b["index"] >= ref_bi):
                b["is_reference"] = True


def _merge_adjacent_blocks(page_data: dict) -> dict:
    """Merge consecutive single-line blocks at the same column position."""
    blocks = page_data["blocks"]
    if len(blocks) < 2:
        return page_data

    merged = []
    current = blocks[0].copy()

    for next_b in blocks[1:]:
        # Same column: horizontal ranges must overlap significantly (handles indented first lines)
        overlap_x0 = max(current["x0"], next_b["x0"])
        overlap_x1 = min(current["x1"], next_b["x1"])
        overlap_w = max(0, overlap_x1 - overlap_x0)
        min_w = min(current["x1"] - current["x0"], next_b["x1"] - next_b["x0"])
        same_column = min_w > 0 and overlap_w > 0.4 * min_w

        # Merge in two cases:
        # 1) Y ranges overlap — same-line splits (e.g. "123 : 456789" with
        #    font/style change on the subtitle number)
        y_overlap = current["y0"] < next_b["y1"] and next_b["y0"] < current["y1"]
        # 2) Tight inter-line gap — consecutive lines of the same paragraph
        #    that got split into separate blocks by a mid-paragraph style change.
        gap = next_b["y0"] - current["y1"]
        fs = max(current.get("font_size", 10), next_b.get("font_size", 10), 8)
        tight_lines = 0 <= gap < fs * 0.7  # intra-paragraph line spacing only

        if same_column and (y_overlap or tight_lines):
            # Never merge reference blocks with non-reference blocks
            if current.get("is_reference") != next_b.get("is_reference"):
                merged.append(current)
                current = next_b.copy()
                continue
            current["y1"] = next_b["y1"]
            current["text"] += " " + next_b["text"]
            current["x1"] = max(current["x1"], next_b["x1"])
            fs1 = current.get("font_size", 10)
            fs2 = next_b.get("font_size", 10)
            current["font_size"] = round((fs1 + fs2) / 2, 1)
        else:
            merged.append(current)
            current = next_b.copy()

    merged.append(current)
    for i, b in enumerate(merged):
        b["index"] = i
    return {**page_data, "blocks": merged}


def generate_translated_pdf(
    original_path: str,
    output_path: str,
    pages_data: list[dict],
    translations: dict[str, str],
    dpi_scale: int = 2,
) -> str:
    """Generate a PDF with English redacted and Chinese text inserted."""
    doc = fitz.open(original_path)

    for page_data in pages_data:
        page_num = page_data["page"]
        if page_num >= len(doc):
            continue
        page = doc[page_num]
        page_height = page.rect.height
        blocks = page_data["blocks"]

        operations = []

        for i, block in enumerate(blocks):
            if block.get("is_reference"):
                continue
            key = f"{page_num}.{block['index']}"
            translation = translations.get(key, "")
            if not translation:
                continue

            orig_rect = fitz.Rect(block["x0"], block["y0"], block["x1"], block["y1"])
            original_fs = block.get("font_size", 10)
            target_font_size = min(original_fs + 1, 16)

            # Compute max bottom (overlap prevention)
            if i + 1 < len(blocks):
                look_ahead = i + 1
                while look_ahead < len(blocks):
                    nb = blocks[look_ahead]
                    if nb["y0"] > block["y1"]:
                        break
                    look_ahead += 1
                if look_ahead < len(blocks):
                    nb = blocks[look_ahead]
                    gap = nb["y0"] - block["y1"]
                    if gap < 5:
                        max_bottom = block["y1"] + gap * 0.8
                    else:
                        max_bottom = nb["y0"] - 2
                else:
                    max_bottom = page_height - 10
            else:
                max_bottom = page_height - 10

            max_bottom = max(max_bottom, block["y1"])

            img_bytes, img_rect = _render_text_image(
                translation, orig_rect.width, target_font_size,
                max(1, max_bottom - orig_rect.y0), dpi_scale,
            )

            final_rect = fitz.Rect(
                orig_rect.x0, orig_rect.y0,
                orig_rect.x1, orig_rect.y0 + img_rect.height,
            )
            if final_rect.y1 > max_bottom:
                final_rect.y1 = max_bottom

            operations.append((final_rect, img_bytes))

        # Redact — always cover the full original block height so no
        # English text remains visible when the translation is shorter.
        for block in blocks:
            key = f"{page_num}.{block['index']}"
            if translations.get(key):
                page.add_redact_annot(
                    fitz.Rect(block["x0"], block["y0"], block["x1"], block["y1"]),
                    fill=(1, 1, 1),
                )
        applied = any(translations.get(f"{page_num}.{b['index']}") for b in blocks)
        if applied:
            page.apply_redactions()

        # Insert images (keep_proportion=True prevents stretching)
        for rect, img_bytes in operations:
            page.insert_image(rect, stream=img_bytes, keep_proportion=True)

    doc.save(output_path)
    doc.close()
    return output_path


def collect_all_blocks(pages_data: list[dict]) -> list[dict]:
    """Flatten pages_data into a single list for translation (skips references)."""
    all_blocks = []
    for page_data in pages_data:
        for block in page_data["blocks"]:
            if block.get("is_reference"):
                continue
            all_blocks.append({
                "key": f"{page_data['page']}.{block['index']}",
                "text": block["text"],
                "page": page_data["page"],
                "index": block["index"],
            })
    return all_blocks


# ── Text wrapping & rendering ──────────────────────────────────────────


def _wrap_text(text: str, max_width_px: float, font: ImageFont.FreeTypeFont) -> list[str]:
    if not text:
        return []
    lines = []
    current = ""
    for char in text:
        if char == "\n":
            continue
        test = current + char
        if font.getlength(test) > max_width_px and current:
            lines.append(current)
            current = char
        else:
            current = test
    if current:
        lines.append(current)
    return lines


def _render_text_image(
    text: str,
    max_width_pt: float,
    target_font_size: float,
    max_height_pt: float,
    dpi_scale: int,
) -> tuple[bytes, fitz.Rect]:
    """Render Chinese text to PNG. Returns (png_bytes, image_rect_in_pdf_units).

    The returned rect height matches the actual rendered content — no stretching.
    """
    text = text.replace("\n", " ")
    if not text or not text.strip():
        buf = io.BytesIO()
        Image.new("RGB", (2, 2), (255, 255, 255)).save(buf, format="PNG")
        return buf.getvalue(), fitz.Rect(0, 0, max_width_pt, 2)

    scale = dpi_scale
    width_px = max(40, min(int(max_width_pt * scale), 4000))
    max_height_px = max(1, max_height_pt * scale)

    sizes_to_try = [
        target_font_size,
        target_font_size - 1,
        target_font_size - 2,
        max(7, int(target_font_size * 0.75)),
    ]

    chosen_px = int(max(7, sizes_to_try[-1]) * scale)
    font = _get_font(chosen_px)
    lines = []
    line_height_px = int(chosen_px * 1.6)
    height_px = line_height_px

    for try_pt in sizes_to_try:
        try_pt = max(7, try_pt)
        try_px = int(try_pt * scale)
        font = _get_font(try_px)
        lines = _wrap_text(text, width_px - 4 - try_px, font)
        line_height_px = int(try_px * 1.6)
        height_px = max(line_height_px, len(lines) * line_height_px + 4)

        if height_px <= max_height_px + 1:
            chosen_px = try_px
            break

    height_px = min(height_px, int(max_height_px))
    height_px = max(1, height_px)

    img = Image.new("RGB", (width_px, height_px), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = 2
    for line in lines:
        draw.text((2, y), line, font=font, fill=(0, 0, 0))
        y += line_height_px

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)

    img_rect = fitz.Rect(0, 0, max_width_pt, height_px / scale)
    return buf.getvalue(), img_rect


# ── Helpers ────────────────────────────────────────────────────────────


def _clean_block_text(text: str) -> str:
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n+", " ", text)
    return text.strip()
