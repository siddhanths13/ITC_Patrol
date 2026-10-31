"""Reads freshly uploaded bills in the background and writes the result to the invoice row."""
import json
import logging
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.matching.clean import clean_invoice_no
from app.matching.service import run_matching
from app.models import Invoice, User
from app.reading.pipeline import UNREAD, BillReader, ReadResult

log = logging.getLogger(__name__)

MONEY = {"taxable", "igst", "cgst", "sgst", "total"}


def apply_result(inv: Invoice, user: User, result: ReadResult) -> None:
    for name, value in result.accepted_values().items():
        if name == "invoice_date":
            setattr(inv, name, date.fromisoformat(value))
        elif name in MONEY:
            setattr(inv, name, Decimal(value))
        else:
            setattr(inv, name, value)
    inv.invoice_no_clean = clean_invoice_no(inv.invoice_no) if inv.invoice_no else None
    notes = list(result.notes)
    if result.buyer_gstin and result.buyer_gstin != user.shop_gstin:
        notes.append(f"This bill is addressed to GSTIN {result.buyer_gstin}, not your shop's GSTIN ({user.shop_gstin}).")
    inv.field_confidence = json.dumps(
        {
            "fields": {
                n: {"value": c.value, "confidence": round(c.confidence, 2), "source": c.source, "accepted": c.accepted}
                for n, c in result.fields.items()
            },
            "notes": notes,
        }
    )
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
        db.commit()
        run_matching(db, user, inv.month)


def _mark_unread(session_factory: sessionmaker, invoice_id: int) -> None:
    with session_factory() as db:
        inv = db.get(Invoice, invoice_id)
        if inv is not None and inv.read_status == "reading":
            inv.read_status = UNREAD
            inv.field_confidence = json.dumps({"fields": {}, "notes": ["Reading failed unexpectedly. Please enter the fields by hand."]})
            db.commit()
