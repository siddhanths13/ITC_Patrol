import json
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import gstin as gstin_mod
from app.auth.deps import current_user
from app.db import get_db
from app.matching import ladder as L
from app.matching import service
from app.matching.clean import clean_gstin, clean_invoice_no
from app.models import CrossPeriodResolution, Gstr2bRow, Invoice, Match, User
from app.reading.service import reading_metadata, retry_eligible
from app.uploads.router import require_unlocked

router = APIRouter(prefix="/api", tags=["matching"])

ZERO = Decimal("0.00")
STATUS_ORDER = [
    L.MATCHED, L.LIKELY, L.MISMATCH, "resolved_mismatch", "reported_later", L.PENDING, L.MISSING, L.ITC_BLOCKED, L.NEEDS_REVIEW
]


class Compared(BaseModel):
    field: str
    bill: str
    gstr2b: str
    same: bool


class ResultItem(BaseModel):
    invoice_id: int
    original_name: str
    content_type: str
    supplier_name: str | None
    supplier_gstin: str | None
    buyer_gstin: str | None
    invoice_no: str | None
    invoice_date: date | None
    bill_total: Decimal | None
    taxable: Decimal | None
    igst: Decimal | None
    cgst: Decimal | None
    sgst: Decimal | None
    cess: Decimal | None
    gstr2b_total: Decimal | None
    status: str
    tier: str
    explanation: str
    compared: list[Compared]
    match_id: int | None
    awaiting_confirmation: bool
    suggested_gstin: str | None
    claimable: bool
    claimable_amount: Decimal
    read_status: str
    retry_eligible: bool
    reading_history: list[dict]
    doubtful: list[str]  # fields read with low confidence: kept as suggestions, never used for matching
    suggestions: dict[str, str]
    read_notes: list[str]
    resolution: dict | None


class NoBillRow(BaseModel):
    row_id: int
    supplier_name: str
    supplier_gstin: str
    invoice_no: str
    invoice_date: date
    total: Decimal
    itc_available: bool
    reason: str


class StatusTotal(BaseModel):
    count: int
    total: Decimal


class Results(BaseModel):
    month: str
    summary: dict[str, StatusTotal]
    claimable_itc: Decimal
    items: list[ResultItem]
    in_2b_no_bill: list[NoBillRow]


def build_results(db: Session, user: User, month: str) -> Results:
    rows = {r.id: r for r in db.scalars(select(Gstr2bRow).where(Gstr2bRow.user_id == user.id))}
    items: list[ResultItem] = []
    summary = {s: StatusTotal(count=0, total=ZERO) for s in STATUS_ORDER}
    used_rows: set[int] = set()
    claimable_total = ZERO

    for inv in db.scalars(select(Invoice).where(Invoice.user_id == user.id, Invoice.month == month).order_by(Invoice.id)):
        m = db.scalar(select(Match).where(Match.invoice_id == inv.id))
        resolution = db.scalar(select(CrossPeriodResolution).where(
            CrossPeriodResolution.user_id == user.id, CrossPeriodResolution.invoice_id == inv.id
        ))
        row = rows.get(m.gstr2b_row_id) if m and m.gstr2b_row_id else None
        if row:
            used_rows.add(row.id)
        detail = json.loads(m.detail) if m else {}
        read = json.loads(inv.field_confidence) if inv.field_confidence else {}
        read_fields = read.get("fields", {})
        manual_fields = set(read.get("manual_fields", []))
        status = m.status if m else L.NEEDS_REVIEW
        resolution_data = None
        resolution_row = rows.get(resolution.resolution_gstr2b_row_id) if resolution and resolution.resolution_gstr2b_row_id else None
        if resolution:
            status = "resolved_mismatch" if resolution.source_status == L.MISMATCH else "reported_later"
            evidence = json.loads(resolution.evidence or "{}")
            original = evidence.get("original", {})
            correction = evidence.get("correction", {})
            resolution_data = {
                "source_month": resolution.source_month,
                "source_status": resolution.source_status,
                "resolution_month": resolution.resolution_month,
                "resolved_at": resolution.resolved_at.isoformat(),
                "original_amount": original.get("gstr2b_total"),
                "invoice_amount": evidence.get("invoice", {}).get("total"),
                "corrected_amount": correction.get("total"),
                "evidence": evidence,
            }
        claimable = bool(m) and service.is_claimable(status, m.owner_confirmed, row.itc_available if row else None)
        if resolution:
            claimable = bool(resolution_row and resolution_row.itc_available)
        amount = (row.igst + row.cgst + row.sgst + row.cess) if (claimable and row) else ZERO
        if resolution and claimable and resolution_row:
            amount = resolution_row.igst + resolution_row.cgst + resolution_row.sgst + resolution_row.cess
        claimable_total += amount
        if status in summary:
            summary[status].count += 1
            summary[status].total += inv.total or ZERO
        items.append(
            ResultItem(
                invoice_id=inv.id, original_name=inv.original_name, content_type=inv.content_type,
                supplier_name=inv.supplier_name, supplier_gstin=inv.supplier_gstin, buyer_gstin=inv.buyer_gstin, invoice_no=inv.invoice_no,
                invoice_date=inv.invoice_date, bill_total=inv.total, taxable=inv.taxable, igst=inv.igst, cgst=inv.cgst,
                sgst=inv.sgst, cess=inv.cess, gstr2b_total=row.invoice_value if row else None,
                status=status, tier=m.tier if m else "-",
                explanation=detail.get("explanation") or "Not compared yet: fill in the bill fields.",
                compared=[Compared(**d) for d in detail.get("compared", [])],
                match_id=m.id if m else None,
                awaiting_confirmation=bool(m) and status == L.LIKELY and m.owner_confirmed is None,
                suggested_gstin=detail.get("suggested_gstin"), claimable=claimable, claimable_amount=amount,
                read_status=inv.read_status,
                retry_eligible=retry_eligible(inv),
                reading_history=read.get("history", []),
                doubtful=[n for n, f in read_fields.items() if n not in manual_fields and not f["accepted"]],
                suggestions={n: f["value"] for n, f in read_fields.items() if n not in manual_fields and not f["accepted"]},
                read_notes=read.get("notes", []),
                resolution=resolution_data,
            )
        )

    # Rows of this month that no bill claimed (C6). Includes rows other months' bills matched against.
    taken = {mm.gstr2b_row_id for mm in db.scalars(select(Match).where(Match.user_id == user.id)) if mm.gstr2b_row_id}
    taken.update(
        resolution.resolution_gstr2b_row_id
        for resolution in db.scalars(select(CrossPeriodResolution).where(CrossPeriodResolution.user_id == user.id))
        if resolution.resolution_gstr2b_row_id
    )
    no_bill = [
        NoBillRow(row_id=r.id, supplier_name=r.supplier_name, supplier_gstin=r.supplier_gstin, invoice_no=r.invoice_no,
                  invoice_date=r.invoice_date, total=r.invoice_value, itc_available=r.itc_available, reason=r.reason)
        for r in rows.values()
        if r.month == month and r.id not in taken
    ]
    return Results(month=month, summary=summary, claimable_itc=claimable_total, items=items, in_2b_no_bill=no_bill)


@router.get("/months/{month}/results", response_model=Results)
def results(month: str, user: User = Depends(require_unlocked), db: Session = Depends(get_db)):
    return build_results(db, user, month)


@router.post("/months/{month}/match", response_model=Results)
def rerun(month: str, user: User = Depends(require_unlocked), db: Session = Depends(get_db)):
    service.run_matching(db, user, month)
    return build_results(db, user, month)


def _own_match(db: Session, user: User, match_id: int) -> Match:
    m = db.scalar(select(Match).where(Match.id == match_id, Match.user_id == user.id))
    if m is None:
        raise HTTPException(404, "Result not found.")
    if m.status != L.LIKELY:
        raise HTTPException(409, "Only a likely match can be confirmed or rejected.")
    return m


@router.post("/matches/{match_id}/confirm", status_code=204)
def confirm(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.confirm(db, user, _own_match(db, user, match_id))


@router.post("/matches/{match_id}/reject", status_code=204)
def reject(match_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    service.reject(db, user, _own_match(db, user, match_id))


class FieldsIn(BaseModel):
    """B7: the owner may correct any field read from a bill. Send only what changes; null/empty clears a field."""

    model_config = {"extra": "forbid"}
    supplier_gstin: str | None = None
    buyer_gstin: str | None = None
    supplier_name: str | None = Field(default=None, max_length=255)
    invoice_no: str | None = Field(default=None, max_length=64)
    invoice_date: date | None = None
    taxable: Decimal | None = Field(default=None, ge=0)
    igst: Decimal | None = Field(default=None, ge=0)
    cgst: Decimal | None = Field(default=None, ge=0)
    sgst: Decimal | None = Field(default=None, ge=0)
    cess: Decimal | None = Field(default=None, ge=0)
    total: Decimal | None = Field(default=None, ge=0)


@router.patch("/bills/{bill_id}/fields", status_code=204)
def correct_fields(bill_id: int, body: FieldsIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inv = db.scalar(select(Invoice).where(Invoice.id == bill_id, Invoice.user_id == user.id))
    if inv is None:
        raise HTTPException(404, "Bill not found.")
    for name in body.model_fields_set:
        value = getattr(body, name)
        if isinstance(value, str):
            value = value.strip() or None
        if name in {"supplier_gstin", "buyer_gstin"} and value:
            value = clean_gstin(value)
            if (err := gstin_mod.validate(value)) is not None:
                raise HTTPException(422, err)
        if isinstance(value, Decimal):
            value = value.quantize(Decimal("0.01"))
        setattr(inv, name, value)
    inv.invoice_no_clean = clean_invoice_no(inv.invoice_no) if inv.invoice_no else None
    metadata = reading_metadata(inv)
    manual_fields = set(metadata.get("manual_fields", []))
    manual_fields.update(body.model_fields_set)
    metadata["manual_fields"] = sorted(manual_fields)
    inv.field_confidence = json.dumps(metadata)
    inv.read_status = "read"
    db.execute(Match.__table__.delete().where(Match.invoice_id == inv.id))  # an edited bill must be compared afresh
    db.commit()
    service.run_matching(db, user, inv.month)
