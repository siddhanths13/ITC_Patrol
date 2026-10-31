"""File validation and storage helpers for uploads (spec B2-B4)."""
import hashlib
import json
import re
import secrets
from pathlib import Path

from fastapi import HTTPException, UploadFile

from app.config import settings

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

# Real type is decided by file content, never by extension or the client's content-type.
_MAGIC = [
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"%PDF-", "application/pdf", ".pdf"),
]


class BadUpload(Exception):
    pass


def check_month(month: str) -> str:
    if not MONTH_RE.match(month):
        raise HTTPException(422, "Month must look like 2026-09.")
    return month


async def read_limited(file: UploadFile) -> bytes:
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise BadUpload(f"File is larger than {settings.max_upload_bytes // (1024 * 1024)} MB.")
    if not data:
        raise BadUpload("File is empty.")
    return data


def sniff_bill(data: bytes) -> tuple[str, str]:
    for magic, content_type, ext in _MAGIC:
        if data.startswith(magic):
            return content_type, ext
    raise BadUpload("Only JPG, PNG or PDF bills are accepted.")


def sniff_gstr2b(data: bytes) -> tuple[str, str]:
    """xlsx is a zip container; json must parse."""
    if data.startswith(b"PK\x03\x04"):
        return "xlsx", ".xlsx"
    try:
        json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise BadUpload("GSTR-2B must be the Excel (.xlsx) or JSON file downloaded from the GST portal.")
    return "json", ".json"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def month_dir(user_id: int, month: str) -> Path:
    return Path(settings.storage_dir) / str(user_id) / month


def save_file(user_id: int, month: str, data: bytes, ext: str, prefix: str = "") -> str:
    """Write under storage/<user_id>/<YYYY-MM>/ with a random name; returns the stored path."""
    folder = month_dir(user_id, month)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{prefix}{secrets.token_hex(16)}{ext}"
    path.write_bytes(data)
    return str(path)


def remove_file(path: str) -> None:
    Path(path).unlink(missing_ok=True)
