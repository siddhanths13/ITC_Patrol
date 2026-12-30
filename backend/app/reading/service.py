"""Reads freshly uploaded bills in the background and writes the result to the invoice row."""
import json
import logging
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy.orm import sessionmaker

from app.matching.clean import clean_invoice_no
from app.matching.service import run_matching
from app.models import Invoice, User
from app.reading.pipeline import UNREAD, BillReader, ReadResult

log = logging.getLogger(__name__)

MONEY = {"taxable", "igst", "cgst", "sgst", "cess", "total"}


def reading_metadata(inv: Invoice) -> dict:
    try:
        value = json.loads(inv.field_confidence or "{}")
    except (TypeError, ValueError):
        value = {}
    return value if isinstance(value, dict) else {}


def record_attempt(metadata: dict, status: str, message: str = "") -> None:
    history = metadata.setdefault("history", [])
    history.append({"at": datetime.now(timezone.utc).isoformat(), "status": status, "message": message})
    del history[:-25]
    metadata["last_attempt_at"] = history[-1]["at"]


def retry_eligible(inv: Invoice) -> bool:
    if inv.read_status in {"uploaded", "unread", "needs_retake"}:
        return True
    if inv.read_status == "reading":
        return False
    metadata = reading_metadata(inv)
    fields = metadata.get("fields", {})
    manual_fields = set(metadata.get("manual_fields", []))
    if any(name not in manual_fields and not field.get("accepted", False) for name, field in fields.items()):
        return True
    required = ("supplier_name", "supplier_gstin", "invoice_no", "invoice_date", "taxable", "total")
    return any(getattr(inv, name) is None for name in required)


def retry_invoice(db: Session, user: User, inv: Invoice, reader: BillReader) -> dict:
    if reader.vision is None:
        raise HTTPException(503, "AI reading is currently unavailable. Please check your API configuration and retry.")
    if inv.read_status == "reading":
        raise HTTPException(409, "This invoice is already being read.")
    path = Path(inv.file_path)
    if not path.is_file():
        raise HTTPException(410, "The stored invoice file is missing, so it cannot be retried.")

    inv.read_status = "reading"
    db.commit()
    try:
        result = reader.read(path.read_bytes(), inv.content_type)
    except Exception:
        message = "Reading failed unexpectedly. Please check the AI service and retry."
        metadata = reading_metadata(inv)
        record_attempt(metadata, "failed", message)
        metadata["notes"] = list(dict.fromkeys(metadata.get("notes", []) + [message]))
        inv.field_confidence = json.dumps(metadata)
        inv.read_status = "unread"
        db.commit()
        return {"success": False, "status": "unread", "message": message}

    apply_result(inv, user, result)
    if result.supplier_email and result.supplier_email_confidence >= 0.8:
        from app.communications.suppliers import save_extracted_email

        save_extracted_email(db, user, inv.supplier_gstin, inv.supplier_name, result.supplier_email)
    unavailable = any("reading service" in note.lower() or "service could not be reached" in note.lower() for note in result.notes)
    metadata = reading_metadata(inv)
    if unavailable:
        message = "AI reading is currently unavailable. Please check your API configuration and retry."
        metadata["notes"] = list(dict.fromkeys(metadata.get("notes", []) + [message]))
        record_attempt(metadata, "unavailable", message)
        inv.field_confidence = json.dumps(metadata)
    else:
        message = "Invoice reading completed." if result.fields else "Nothing could be read from this bill. Please verify it manually."
    db.commit()
    run_matching(db, user, inv.month)
    return {"success": bool(result.fields) and not unavailable, "status": inv.read_status, "message": message}


def apply_result(inv: Invoice, user: User, result: ReadResult) -> None:
    metadata = reading_metadata(inv)
    manual_fields = set(metadata.get("manual_fields", []))
    for name, value in result.accepted_values().items():
        if name in manual_fields:
            continue
        if name == "invoice_date":
            setattr(inv, name, date.fromisoformat(value))
        elif name in MONEY:
            setattr(inv, name, Decimal(value))
        else:
            setattr(inv, name, value)
    inv.invoice_no_clean = clean_invoice_no(inv.invoice_no) if inv.invoice_no else None
    if result.buyer_gstin and result.buyer_gstin_confidence >= 0.8 and "buyer_gstin" not in manual_fields:
        inv.buyer_gstin = result.buyer_gstin
    notes = list(result.notes)
    if result.buyer_gstin and result.buyer_gstin != user.shop_gstin:
        notes.append(f"This bill is addressed to GSTIN {result.buyer_gstin}, not your shop's GSTIN ({user.shop_gstin}).")
    metadata_fields = metadata.setdefault("fields", {})
    if result.fields:
        metadata_fields.update({
            n: {"value": c.value, "confidence": round(c.confidence, 2), "source": c.source, "accepted": c.accepted}
            for n, c in result.fields.items()
        })
    if result.buyer_gstin:
        metadata_fields["buyer_gstin"] = {
            "value": result.buyer_gstin,
            "confidence": round(result.buyer_gstin_confidence, 2),
            "source": result.buyer_gstin_source,
            "accepted": result.buyer_gstin_confidence >= 0.8,
        }
    metadata["buyer_gstin"] = result.buyer_gstin or metadata.get("buyer_gstin")
    if result.supplier_email:
        metadata_fields["supplier_email"] = {
            "value": result.supplier_email,
            "confidence": round(result.supplier_email_confidence, 2),
            "source": "vision",
            "accepted": False,
        }
    metadata["notes"] = notes if result.fields or not metadata.get("notes") else list(dict.fromkeys(metadata["notes"] + notes))
    record_attempt(metadata, result.status, "; ".join(result.notes))
    inv.field_confidence = json.dumps(metadata)
    if result.fields or inv.read_status not in {"read", "needs_retake"}:
        inv.read_status = result.status


def process_bills(session_factory: sessionmaker, reader: BillReader, invoice_ids: list[int]) -> None:
    """Runs after the upload response is sent. One bill failing never stops the others."""
    for invoice_id in invoice_ids:
        try:
            _process_one(session_factory, reader, invoice_id)
        except Exception:
            log.exception("Reading bill %s failed", invoice_id)  # no file contents or fields are logged
            _mark_unread(session_factory, invoice_id)


def _process_one(session_factory: sessionmaker, reader: BillReader, invoice_id: int) -> None:
    with session_factory() as db:
        inv = db.get(Invoice, invoice_id)
        if inv is None or inv.read_status != "reading":
            return
        data, content_type, path = Path(inv.file_path).read_bytes(), inv.content_type, inv.file_path
    result = reader.read(data, content_type)  # slow (network): no database session held open meanwhile
    with session_factory() as db:
        inv = db.get(Invoice, invoice_id)
        if inv is None or inv.read_status != "reading":  # the owner corrected the bill by hand meanwhile
            return
        user = db.get(User, inv.user_id)
        apply_result(inv, user, result)
        if result.supplier_email and result.supplier_email_confidence >= 0.8:
            from app.communications.suppliers import save_extracted_email

            save_extracted_email(db, user, inv.supplier_gstin, inv.supplier_name, result.supplier_email)
        db.commit()
        run_matching(db, user, inv.month)


def _mark_unread(session_factory: sessionmaker, invoice_id: int) -> None:
    with session_factory() as db:
        inv = db.get(Invoice, invoice_id)
        if inv is not None and inv.read_status == "reading":
            inv.read_status = UNREAD
            metadata = reading_metadata(inv)
            message = "Reading failed unexpectedly. Please enter the fields by hand."
            metadata["notes"] = list(dict.fromkeys(metadata.get("notes", []) + [message]))
            record_attempt(metadata, "failed", message)
            inv.field_confidence = json.dumps(metadata)
            db.commit()
