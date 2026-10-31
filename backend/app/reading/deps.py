from functools import lru_cache

from app.config import settings
from app.reading.ocr import load_engine
from app.reading.pipeline import BillReader
from app.reading.vision import GeminiVisionExtractor


@lru_cache
def _build_reader() -> BillReader:
    vision = None
    if settings.gemini_api_key:
        vision = GeminiVisionExtractor(settings.gemini_api_key, settings.gemini_model, settings.gemini_timeout_seconds)
    return BillReader(vision=vision, ocr=load_engine())


def get_reader() -> BillReader:
    """FastAPI dependency; tests override it so they never reach the real service."""
    return _build_reader()
