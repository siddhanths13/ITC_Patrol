from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.auth.router import router as auth_router
from app.config import settings
from app.db import Base, engine
from app.matching.router import router as matching_router
from app.uploads.router import router as uploads_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Dev convenience only; Alembic migrations replace this before any real deployment.
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="GST Credit Guardian", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(uploads_router)
app.include_router(matching_router)


@app.get("/api/health")
def health():
    # Says whether bills are read with Gemini or from QR codes only. Never exposes the key.
    return {"ok": True, "reading": "gemini" if settings.gemini_api_key else "qr-only"}
