import json
from pathlib import Path
from pydantic_settings import BaseSettings

DATA_DIR = Path(__file__).parent.parent / "data"
UPLOAD_DIR = Path(__file__).parent.parent / "uploads"
SETTINGS_FILE = DATA_DIR / "settings.json"


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    return {}


def save_settings(data: dict):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class Settings(BaseSettings):
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    translation_chunk_size: int = 2000
    max_concurrent_requests: int = 3

    def to_dict(self) -> dict:
        return {
            "openai_api_key": self.openai_api_key,
            "openai_base_url": self.openai_base_url,
            "openai_model": self.openai_model,
            "translation_chunk_size": self.translation_chunk_size,
            "max_concurrent_requests": self.max_concurrent_requests,
        }

    @classmethod
    def from_saved(cls) -> "Settings":
        saved = load_settings()
        return cls(**{k: v for k, v in saved.items() if k in cls.model_fields})
