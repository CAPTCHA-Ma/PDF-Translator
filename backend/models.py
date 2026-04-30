from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from pydantic import BaseModel, Field

DATA_DIR = Path(__file__).parent.parent / "data"

# ── Legacy: paragraph-based models ────────────────────────────────────


class PaperParagraph(BaseModel):
    index: int
    text: str
    translation: str = ""


# ── New: block-based models for page-preserving overlay ────────────────


class TextBlock(BaseModel):
    index: int
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    translation: str = ""
    font_size: float = 10.0
    is_reference: bool = False


class PageData(BaseModel):
    page: int
    width: float
    height: float
    blocks: list[TextBlock] = []


class Paper(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    filename: str
    original_file: str = ""
    # Legacy text-only mode
    paragraphs: list[PaperParagraph] = []
    # New page-preserving mode
    pages: list[PageData] = []
    page_count: int = 0
    output_pdf: str = ""  # path to translated PDF
    translation_mode: str = "overlay"  # "overlay" | "text"
    status: str = "pending"
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat())
    error_message: str = ""

    def save(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = DATA_DIR / f"{self.id}.json"
        path.write_text(
            self.model_dump_json(indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, paper_id: str) -> "Paper | None":
        path = DATA_DIR / f"{paper_id}.json"
        if not path.exists():
            return None
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    @classmethod
    def list_all(cls) -> list["Paper"]:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        papers = []
        for p in sorted(DATA_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.name == "settings.json":
                continue
            papers.append(cls.model_validate_json(p.read_text(encoding="utf-8")))
        return papers


class TranslateRequest(BaseModel):
    paper_id: str
    mode: str = "overlay"  # "overlay" or "text"


class SettingsUpdate(BaseModel):
    openai_api_key: str | None = None
    openai_base_url: str | None = None
    openai_model: str | None = None
    translation_chunk_size: int | None = None
    max_concurrent_requests: int | None = None
