from dataclasses import asdict

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.deps import current_user
from app.db import get_db, get_session_factory, utcnow
from app.models import Gstr2bRow, Gstr2bUpload, Invoice, User
from app.matching import service as matching
from app.parsers import gstr2b as parser
from app.reading.deps import get_reader
from app.reading.pipeline import BillReader
from app.reading.service import process_bills
from app.uploads import service as svc

router = APIRouter(prefix="/api", tags=["uploads"])


class BillOut(BaseModel):
    id: int
    original_name: str
    content_type: str
    read_status: str
    month: str


class BillResult(BaseModel):
    name: str
    outcome: str  # saved | duplicate | rejected
    message: str = ""
    bill: BillOut | None = None


class Gstr2bOut(BaseModel):
    original_name: str
    kind: str
    uploaded_at: str


class MonthStatus(BaseModel):
    month: str
    bills: int
    gstr2b: Gstr2bOut | None
    unlocked: bool
    missing: list[str]


def _bill_out(b: Invoice) -> BillOut:
    return BillOut(id=b.id, original_name=b.original_name, content_type=b.content_type, read_status=b.read_status, month=b.month)


def month_status(db: Session, user: User, month: str) -> MonthStatus:
    n = db.scalar(select(func.count()).select_from(Invoice).where(Invoice.user_id == user.id, Invoice.month == month)) or 0
    g = db.scalar(select(Gstr2bUpload).where(Gstr2bUpload.user_id == user.id, Gstr2bUpload.month == month))
    missing = []
    if n == 0:
        missing.append("bills")
    if g is None:
        missing.append("GSTR-2B")
    return MonthStatus(
        month=month,
        bills=n,
        gstr2b=Gstr2bOut(original_name=g.original_name, kind=g.kind, uploaded_at=g.uploaded_at.isoformat()) if g else None,
        unlocked=not missing,
        missing=missing,
    )


def require_unlocked(month: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
    """B6: dashboard and email routes depend on this."""
    svc.check_month(month)
    st = month_status(db, user, month)
    if not st.unlocked:
        raise HTTPException(409, f"Upload {' and '.join(st.missing)} for {month} first.")
    return user


@router.get("/months/{month}/status", response_model=MonthStatus)
def status(month: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return month_status(db, user, svc.check_month(month))


@router.get("/months/{month}/bills", response_model=list[BillOut])
def list_bills(month: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Invoice).where(Invoice.user_id == user.id, Invoice.month == svc.check_month(month)).order_by(Invoice.id)
    )
    return [_bill_out(b) for b in rows]


@router.post("/months/{month}/bills", response_model=list[BillResult])
async def upload_bills(
    month: str,
    files: list[UploadFile],
    background: BackgroundTasks,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
    session_factory: sessionmaker = Depends(get_session_factory),
    reader: BillReader = Depends(get_reader),
):
    svc.check_month(month)
    results: list[BillResult] = []
    saved_ids: list[int] = []
    for f in files:
        name = f.filename or "bill"
        try:
            data = await svc.read_limited(f)
            content_type, ext = svc.sniff_bill(data)
        except svc.BadUpload as e:
            results.append(BillResult(name=name, outcome="rejected", message=str(e)))
            continue
        digest = svc.sha256(data)
        dup = db.scalar(
            select(Invoice.id).where(Invoice.user_id == user.id, Invoice.month == month, Invoice.file_hash == digest)
        )
        if dup:
            results.append(BillResult(name=name, outcome="duplicate", message="Already uploaded for this month."))
            continue
        bill = Invoice(
            user_id=user.id,
            month=month,
            file_path=svc.save_file(user.id, month, data, ext),
            original_name=name[:255],
            content_type=content_type,
            file_hash=digest,
            read_status="reading",
        )
        db.add(bill)
        db.commit()
        saved_ids.append(bill.id)
        results.append(BillResult(name=name, outcome="saved", bill=_bill_out(bill)))
    if saved_ids:  # B5: reading happens after the response, so the page is never blocked
        background.add_task(process_bills, session_factory, reader, saved_ids)
    return results


@router.get("/bills/{bill_id}/file")
def bill_file(bill_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    bill = db.scalar(select(Invoice).where(Invoice.id == bill_id, Invoice.user_id == user.id))
    if bill is None:  # same answer for "missing" and "someone else's"
        raise HTTPException(404, "Bill not found.")
    return FileResponse(
        bill.file_path, media_type=bill.content_type, headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private"}
    )


@router.put("/months/{month}/gstr2b", response_model=MonthStatus)
async def upload_gstr2b(
    month: str, file: UploadFile, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    svc.check_month(month)
    try:
        data = await svc.read_limited(file)
        kind, ext = svc.sniff_gstr2b(data)
    except svc.BadUpload as e:
        raise HTTPException(422, str(e))
    try:
        parsed = parser.parse(data, kind)
    except parser.ParseError as e:
        raise HTTPException(422, str(e))
    # Guard against the wrong file: another month's return, or another GSTIN's.
    if parsed.period and parsed.period != month:
        raise HTTPException(422, f"This GSTR-2B is for {parsed.period}, but you selected {month}.")
    if parsed.recipient_gstin and parsed.recipient_gstin != user.shop_gstin:
        raise HTTPException(422, f"This GSTR-2B belongs to GSTIN {parsed.recipient_gstin}, not your shop ({user.shop_gstin}).")
    existing = db.scalar(select(Gstr2bUpload).where(Gstr2bUpload.user_id == user.id, Gstr2bUpload.month == month))
    new_path = svc.save_file(user.id, month, data, ext, prefix="gstr2b-")
    if existing:  # B3: re-uploading replaces the old file
        svc.remove_file(existing.file_path)
        existing.file_path, existing.original_name = new_path, (file.filename or "gstr2b")[:255]
        existing.kind, existing.file_hash = kind, svc.sha256(data)
        existing.uploaded_at = utcnow()
    else:
        db.add(
            Gstr2bUpload(
                user_id=user.id,
                month=month,
                file_path=new_path,
                original_name=(file.filename or "gstr2b")[:255],
                kind=kind,
                file_hash=svc.sha256(data),
            )
        )
    matching.reset_month_rows(db, user, month)
    db.execute(delete(Gstr2bRow).where(Gstr2bRow.user_id == user.id, Gstr2bRow.month == month))
    db.add_all(Gstr2bRow(user_id=user.id, month=month, **asdict(r)) for r in parsed.rows)
    db.commit()
    matching.run_matching(db, user, month)
    return month_status(db, user, month)
