"""
FastAPI application for PDF Reader - academic paper translation assistant.
Supports both text-mode (side-by-side) and overlay-mode (in-place PDF translation).
"""

import io
import shutil
from pathlib import Path

import fitz
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.requests import Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from backend.config import Settings, save_settings
from backend.models import (
    Paper, PaperParagraph, PageData, TextBlock,
    SettingsUpdate, TranslateRequest,
)
from backend.pdf_parser import extract_text_from_pdf
from backend.pdf_overlay import (
    extract_blocks_per_page, generate_translated_pdf, collect_all_blocks,
)
from backend.translator import translate_paragraphs, translate_blocks

BASE_DIR = Path(__file__).parent.parent
UPLOAD_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "outputs"

app = FastAPI(title="PDF Reader - Paper Translation Assistant")
app.mount("/static", StaticFiles(directory=BASE_DIR / "frontend" / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "frontend" / "templates")
templates.env.cache = None


def get_settings() -> Settings:
    return Settings.from_saved()


# ── Page routes ────────────────────────────────────────────────────────


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    papers = [p.model_dump() for p in Paper.list_all()]
    return templates.TemplateResponse(
        request, "index.html",
        {"papers": papers, "settings": get_settings().to_dict()},
    )


@app.get("/reader/{paper_id}", response_class=HTMLResponse)
async def reader(request: Request, paper_id: str):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return templates.TemplateResponse(
        request, "reader.html",
        {"paper": paper.model_dump(), "settings": get_settings().to_dict()},
    )


# ── API: Upload ───────────────────────────────────────────────────────


@app.post("/api/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    paper = Paper(filename=file.filename)
    file_path = UPLOAD_DIR / f"{paper.id}.pdf"

    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    paper.original_file = str(file_path.relative_to(BASE_DIR))

    try:
        # Extract paragraphs (legacy text mode)
        paragraphs = extract_text_from_pdf(str(file_path))
        paper.paragraphs = [PaperParagraph(index=i, text=p) for i, p in enumerate(paragraphs)]

        # Extract blocks with positions (overlay mode)
        pages_data = extract_blocks_per_page(str(file_path))
        paper.pages = [
            PageData(
                page=pd["page"],
                width=pd["width"],
                height=pd["height"],
                blocks=[
                    TextBlock(
                        index=b["index"],
                        x0=b["x0"], y0=b["y0"], x1=b["x1"], y1=b["y1"],
                        text=b["text"], font_size=b.get("font_size", 10),
                        is_reference=b.get("is_reference", False),
                    )
                    for b in pd["blocks"]
                ],
            )
            for pd in pages_data
        ]
        paper.page_count = len(pages_data)

    except Exception as e:
        paper.status = "error"
        paper.error_message = str(e)

    paper.save()
    return JSONResponse(paper.model_dump())


# ── API: Translate ────────────────────────────────────────────────────


@app.post("/api/translate")
async def translate_paper(request: TranslateRequest):
    paper = Paper.load(request.paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(status_code=400, detail="API key not configured")

    paper.status = "processing"
    paper.translation_mode = request.mode
    paper.save()

    pdf_path = BASE_DIR / paper.original_file

    try:
        if request.mode == "overlay":
            # Block-level translation
            all_blocks = collect_all_blocks([pd.model_dump() for pd in paper.pages])
            if not all_blocks:
                raise ValueError("No text blocks found in PDF")

            translations = await translate_blocks(all_blocks, settings)

            # Store translations in paper model
            for page_data in paper.pages:
                for block in page_data.blocks:
                    key = f"{page_data.page}.{block.index}"
                    if key in translations:
                        block.translation = translations[key]

            # Generate translated PDF
            OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            output_path = OUTPUT_DIR / f"{paper.id}_zh.pdf"

            generate_translated_pdf(
                str(pdf_path),
                str(output_path),
                [pd.model_dump() for pd in paper.pages],
                {
                    f"{pd.page}.{b.index}": b.translation
                    for pd in paper.pages
                    for b in pd.blocks
                    if b.translation
                },
            )
            paper.output_pdf = str(output_path.relative_to(BASE_DIR))

        else:
            # Legacy text-mode translation
            texts = [p.text for p in paper.paragraphs]
            translations = await translate_paragraphs(texts, settings)
            for i, t in enumerate(translations):
                if i < len(paper.paragraphs):
                    paper.paragraphs[i].translation = t

        paper.status = "completed"
    except Exception as e:
        paper.status = "error"
        paper.error_message = str(e)

    paper.save()
    return JSONResponse(paper.model_dump())


# ── API: Page images ──────────────────────────────────────────────────


@app.get("/api/paper/{paper_id}/page/{page_num}/image")
async def get_page_image(paper_id: str, page_num: int):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    pdf_path = BASE_DIR / paper.original_file
    doc = fitz.open(str(pdf_path))
    if page_num < 0 or page_num >= len(doc):
        doc.close()
        raise HTTPException(status_code=404, detail="Page not found")

    pix = doc[page_num].get_pixmap(dpi=150)
    doc.close()
    return Response(content=pix.tobytes("png"), media_type="image/png")


@app.get("/api/paper/{paper_id}/page/{page_num}/translated-image")
async def get_translated_page_image(paper_id: str, page_num: int):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    output_path = BASE_DIR / paper.output_pdf
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Translated PDF not found")

    doc = fitz.open(str(output_path))
    if page_num < 0 or page_num >= len(doc):
        doc.close()
        raise HTTPException(status_code=404, detail="Page not found")

    pix = doc[page_num].get_pixmap(dpi=150)
    doc.close()
    return Response(content=pix.tobytes("png"), media_type="image/png")


# ── API: Block debug visualization ─────────────────────────────────────

COLORS = [
    (1, 0, 0), (0, 0, 1), (0, 0.6, 0), (1, 0.5, 0), (0.6, 0, 0.6),
    (0, 0.6, 0.6), (1, 0, 0.5), (0.4, 0.2, 0), (0, 0.4, 0.8), (0.8, 0.4, 0),
]


@app.get("/api/paper/{paper_id}/page/{page_num}/blocks-debug")
async def get_page_blocks_debug(
    paper_id: str, page_num: int, detail: str = "blocks",
):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    pdf_path = str(BASE_DIR / paper.original_file)
    doc = fitz.open(pdf_path)
    if page_num < 0 or page_num >= len(doc):
        doc.close()
        raise HTTPException(status_code=404, detail="Page not found")

    page = doc[page_num]

    if detail == "lines":
        # Raw line-level view
        page_dict = page.get_text("dict")
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0 or "lines" not in block:
                continue
            for line in block["lines"]:
                ly0, ly1 = line["bbox"][1], line["bbox"][3]
                lx0, lx1 = line["bbox"][0], line["bbox"][2]
                page.draw_rect(
                    fitz.Rect(lx0, ly0, lx1, ly1),
                    color=(0, 0.4, 0.9), width=0.8,
                )
                snippet = "".join(s.get("text", "") for s in line.get("spans", []))[:40]
                page.insert_text(
                    fitz.Point(lx0 + 2, ly0 + 8),
                    snippet,
                    fontname="helv",
                    fontsize=6,
                    color=(0, 0.4, 0.9),
                )

    elif detail == "raw_blocks":
        # Blocks BEFORE merging (direct from extract_blocks_per_page)
        from backend.pdf_overlay import extract_blocks_per_page
        raw_pages = extract_blocks_per_page(pdf_path, merge=False)
        raw_page = next((rp for rp in raw_pages if rp["page"] == page_num), None)
        if raw_page:
            for block in raw_page["blocks"]:
                color = COLORS[block["index"] % len(COLORS)]
                rect = fitz.Rect(block["x0"], block["y0"], block["x1"], block["y1"])
                page.draw_rect(rect, color=color, width=1.5)
                page.insert_text(
                    fitz.Point(block["x0"] + 2, block["y0"] + 10),
                    str(block["index"]),
                    fontname="helv",
                    fontsize=8,
                    color=color,
                )

    else:
        # Merged block view (stored in paper.pages)
        page_data = next((pd for pd in paper.pages if pd.page == page_num), None)
        if page_data:
            for block in page_data.blocks:
                color = COLORS[block.index % len(COLORS)]
                rect = fitz.Rect(block.x0, block.y0, block.x1, block.y1)
                page.draw_rect(rect, color=color, width=1.5)
                page.insert_text(
                    fitz.Point(block.x0 + 2, block.y0 + 10),
                    str(block.index),
                    fontname="helv",
                    fontsize=8,
                    color=color,
                )

    pix = page.get_pixmap(dpi=150)
    doc.close()
    return Response(content=pix.tobytes("png"), media_type="image/png")


# ── API: Download ─────────────────────────────────────────────────────


@app.get("/api/paper/{paper_id}/download")
async def download_translated_pdf(paper_id: str):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    if not paper.output_pdf:
        raise HTTPException(status_code=404, detail="Translated PDF not available")

    output_path = BASE_DIR / paper.output_pdf
    download_name = f"{Path(paper.filename).stem}_zh.pdf"
    return FileResponse(
        str(output_path),
        media_type="application/pdf",
        filename=download_name,
    )


# ── API: Paper CRUD ───────────────────────────────────────────────────


@app.get("/api/paper/{paper_id}")
async def get_paper(paper_id: str):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    return JSONResponse(paper.model_dump())


@app.get("/api/papers")
async def list_papers():
    return JSONResponse([p.model_dump() for p in Paper.list_all()])


@app.delete("/api/paper/{paper_id}")
async def delete_paper(paper_id: str):
    paper = Paper.load(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")

    for rel_path in [paper.original_file, paper.output_pdf]:
        if rel_path:
            p = BASE_DIR / rel_path
            if p.exists():
                p.unlink()

    data_path = BASE_DIR / "data" / f"{paper_id}.json"
    if data_path.exists():
        data_path.unlink()

    return JSONResponse({"status": "deleted"})


# ── API: Settings ─────────────────────────────────────────────────────


@app.get("/api/settings")
async def get_api_settings():
    return JSONResponse(get_settings().to_dict())


@app.post("/api/settings")
async def update_settings(update: SettingsUpdate):
    current = get_settings()
    update_data = update.model_dump(exclude_none=True)
    for key, value in update_data.items():
        setattr(current, key, value)
    save_settings(current.to_dict())
    return JSONResponse(current.to_dict())
