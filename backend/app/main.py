from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import inspect, text

from app.auth.router import router as auth_router
from app.config import settings
from app.communications.router import router as communications_router
from app.db import Base, engine
from app.matching.router import router as matching_router
from app.reading.router import router as reading_router
from app.uploads.router import router as uploads_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Dev convenience only; Alembic migrations replace this before any real deployment.
    Base.metadata.create_all(engine)
    columns = {column["name"] for column in inspect(engine).get_columns("invoices")}
    oauth_state_columns = {column["name"] for column in inspect(engine).get_columns("gmail_oauth_states")}
    with engine.begin() as connection:
        if "buyer_gstin" not in columns:
            connection.execute(text("ALTER TABLE invoices ADD COLUMN buyer_gstin VARCHAR(15)"))
        if "cess" not in columns:
            connection.execute(text("ALTER TABLE invoices ADD COLUMN cess NUMERIC(14, 2)"))
        if "session_token_hash" not in oauth_state_columns:
            connection.execute(text("ALTER TABLE gmail_oauth_states ADD COLUMN session_token_hash VARCHAR(64)"))
    yield


app = FastAPI(title="GST Credit Guardian", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(uploads_router)
app.include_router(matching_router)
app.include_router(reading_router)
app.include_router(communications_router)


@app.get("/api/health")
def health():
    # Says whether bills are read with Gemini or from QR codes only. Never exposes the key.
    return {"ok": True, "reading": "gemini" if settings.gemini_api_key else "qr-only"}
