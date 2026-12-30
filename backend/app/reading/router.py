import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.db import get_db
from app.models import Invoice, User
from app.reading.deps import get_reader
from app.reading.pipeline import BillReader
from app.reading.service import reading_metadata, retry_eligible, retry_invoice
from app.uploads import service as upload_service

router = APIRouter(prefix="/api/invoices", tags=["reading"])


class ReadingStatus(BaseModel):
    invoice_id: int
    original_name: str
    read_status: str
    retry_eligible: bool
    last_attempt_at: str | None
    history: list[dict]
    notes: list[str]


def _owned_invoice(db: Session, user: User, invoice_id: int) -> Invoice:
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id, Invoice.user_id == user.id))
    if invoice is None:
        raise HTTPException(404, "Invoice not found.")
    return invoice


@router.post("/{invoice_id}/retry-reading")
def retry_reading(
    invoice_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    reader: BillReader = Depends(get_reader),
):
    invoice = _owned_invoice(db, user, invoice_id)
    result = retry_invoice(db, user, invoice, reader)
    return {"invoice_id": invoice.id, **result}


@router.post("/retry-failed-readings")
def retry_failed_readings(
    month: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    reader: BillReader = Depends(get_reader),
):
    if reader.vision is None:
        raise HTTPException(503, "AI reading is currently unavailable. Please check your API configuration and retry.")
    query = select(Invoice).where(Invoice.user_id == user.id).order_by(Invoice.id)
    if month is not None:
        query = query.where(Invoice.month == upload_service.check_month(month))
    invoices = [invoice for invoice in db.scalars(query) if retry_eligible(invoice)]
    outcomes = []
    for invoice in invoices:
        try:
            outcome = retry_invoice(db, user, invoice, reader)
        except HTTPException as error:
            outcome = {"success": False, "status": invoice.read_status, "message": error.detail}
        outcomes.append({"invoice_id": invoice.id, "original_name": invoice.original_name, **outcome})
    succeeded = sum(outcome["success"] for outcome in outcomes)
    return {
        "total": len(outcomes),
        "processed": len(outcomes),
        "succeeded": succeeded,
        "failed": len(outcomes) - succeeded,
        "results": outcomes,
    }


@router.get("/{invoice_id}/reading-status", response_model=ReadingStatus)
def reading_status(invoice_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    invoice = _owned_invoice(db, user, invoice_id)
    metadata = reading_metadata(invoice)
    return ReadingStatus(
        invoice_id=invoice.id,
        original_name=invoice.original_name,
        read_status=invoice.read_status,
        retry_eligible=retry_eligible(invoice),
        last_attempt_at=metadata.get("last_attempt_at"),
        history=metadata.get("history", []),
        notes=metadata.get("notes", []),
    )
