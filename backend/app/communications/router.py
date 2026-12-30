import io
import logging
from datetime import timedelta
from typing import NamedTuple

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.auth.security import hash_token
from app.config import settings
from app.db import get_db, utcnow
from app.models import Communication, GmailConnection, Invoice, LoginSession, Supplier, SupplierEmail, User
from app.communications import gmail, service, suppliers

router = APIRouter(prefix="/api", tags=["supplier-communication"])
log = logging.getLogger(__name__)


class GmailOAuthContext(NamedTuple):
    user: User
    session: LoginSession
    session_token_hash: str


def gmail_oauth_context(request: Request, db: Session = Depends(get_db)) -> GmailOAuthContext:
    """Authenticate OAuth GETs with the browser session while emitting only safe diagnostics."""
    session_token = request.cookies.get(settings.session_cookie)
    if not session_token:
        log.warning("gmail_oauth_session_cookie_missing")
        raise HTTPException(401, "Not logged in. Sign in again before connecting Gmail.")
    token_hash = hash_token(session_token)
    session = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_hash))
    now = utcnow()
    if session is None or session.expires_at < now:
        if session is not None:
            db.delete(session)
            db.commit()
        log.warning("gmail_oauth_session_hash_mismatch")
        raise HTTPException(401, "Your login session is invalid or expired. Sign in again before connecting Gmail.")
    user = db.get(User, session.user_id)
    if user is None:
        log.warning("gmail_oauth_session_hash_mismatch")
        raise HTTPException(401, "Not logged in.")
    session.last_seen = now
    session.expires_at = now + timedelta(days=settings.session_idle_days)
    db.commit()
    return GmailOAuthContext(user, session, token_hash)


class SupplierIn(BaseModel):
    gstin: str
    name: str = Field(min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    contact_person: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None


class SupplierPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, max_length=40)
    contact_person: str | None = Field(default=None, max_length=255)
    email: EmailStr | None = None


class SupplierOut(BaseModel):
    id: int
    gstin: str
    name: str
    phone: str | None
    contact_person: str | None
    created_at: str
    emails: list[dict]


def _supplier_out(db: Session, supplier: Supplier) -> SupplierOut:
    emails = list(db.scalars(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id).order_by(SupplierEmail.id)))
    return SupplierOut(
        id=supplier.id,
        gstin=supplier.gstin,
        name=supplier.name,
        phone=supplier.phone,
        contact_person=supplier.contact_person,
        created_at=supplier.created_at.isoformat(),
        emails=[{
            "id": record.id,
            "email": record.email,
            "verified": record.verified,
            "source": record.source,
            "created_at": record.created_at.isoformat(),
        } for record in emails],
    )


def _owned_supplier(db: Session, user: User, supplier_id: int) -> Supplier:
    supplier = db.scalar(select(Supplier).where(Supplier.id == supplier_id, Supplier.user_id == user.id))
    if supplier is None:
        raise HTTPException(404, "Supplier not found.")
    return supplier


def _communication_out(row: Communication) -> dict:
    return {
        "id": row.id,
        "supplier_id": row.supplier_id,
        "supplier_gstin": row.supplier_gstin,
        "supplier_email": row.supplier_email,
        "invoice_id": row.invoice_id,
        "discrepancy_type": row.discrepancy_type,
        "discrepancy_period": row.discrepancy_period,
        "subject": row.subject,
        "body": row.body,
        "status": row.status,
        "gmail_message_id": row.gmail_message_id,
        "created_at": row.created_at.isoformat(),
        "approved_by": row.approved_by,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
    }


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Supplier).where(Supplier.user_id == user.id).order_by(Supplier.name, Supplier.gstin))
    return [_supplier_out(db, supplier) for supplier in rows]


@router.get("/suppliers/by-gstin/{gstin}", response_model=SupplierOut)
def supplier_by_gstin(gstin: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    normalized = gstin.upper().strip()
    supplier = db.scalar(select(Supplier).where(Supplier.user_id == user.id, Supplier.gstin == normalized))
    if supplier is None:
        raise HTTPException(404, "No supplier is saved for this GSTIN.")
    return _supplier_out(db, supplier)


@router.post("/suppliers", response_model=SupplierOut, status_code=201)
def create_supplier(body: SupplierIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    supplier = suppliers.get_or_create_supplier(db, user, body.gstin, body.name)
    supplier.phone = body.phone
    supplier.contact_person = body.contact_person
    supplier.updated_at = utcnow()
    if body.email:
        normalized = suppliers.normalize_email(str(body.email))
        record = db.scalar(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id, SupplierEmail.email == normalized))
        if record is None:
            db.add(SupplierEmail(supplier_id=supplier.id, email=normalized, source="manual", verified=False))
    db.commit()
    db.refresh(supplier)
    return _supplier_out(db, supplier)


@router.patch("/suppliers/{supplier_id}", response_model=SupplierOut)
def patch_supplier(supplier_id: int, body: SupplierPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    supplier = _owned_supplier(db, user, supplier_id)
    for key in ("name", "phone", "contact_person"):
        if key in body.model_fields_set:
            setattr(supplier, key, getattr(body, key).strip() if getattr(body, key) else None)
    if body.email:
        normalized = suppliers.normalize_email(str(body.email))
        record = db.scalar(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id, SupplierEmail.email == normalized))
        if record is None:
            db.add(SupplierEmail(supplier_id=supplier.id, email=normalized, source="manual", verified=False))
    supplier.updated_at = utcnow()
    db.commit()
    return _supplier_out(db, supplier)


@router.post("/suppliers/{supplier_id}/emails/{email_id}/verify", response_model=SupplierOut)
def verify_supplier_email(supplier_id: int, email_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    supplier = _owned_supplier(db, user, supplier_id)
    record = db.scalar(select(SupplierEmail).where(SupplierEmail.id == email_id, SupplierEmail.supplier_id == supplier.id))
    if record is None:
        raise HTTPException(404, "Supplier email not found.")
    suppliers.mark_verified(db, user, record)
    for month in db.scalars(select(Invoice.month).where(Invoice.user_id == user.id).distinct()):
        service.prepare_drafts_for_month(db, user, month)
    return _supplier_out(db, supplier)


@router.post("/suppliers/import")
async def import_suppliers(file: UploadFile = File(...), user: User = Depends(current_user), db: Session = Depends(get_db)):
    data = await file.read(10 * 1024 * 1024 + 1)
    if not data or len(data) > 10 * 1024 * 1024:
        raise HTTPException(422, "Import file must be non-empty and no larger than 10 MB.")
    filename = (file.filename or "").lower()
    try:
        frame = pd.read_excel(io.BytesIO(data)) if filename.endswith((".xlsx", ".xls")) else pd.read_csv(io.BytesIO(data)) if filename.endswith(".csv") else None
        if frame is None:
            raise HTTPException(422, "Import a CSV or Excel .xlsx file.")
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(422, "Supplier import file could not be read.") from error
    frame.columns = [str(column).strip().lower().replace(" ", "_") for column in frame.columns]
    if not {"gstin", "name"}.issubset(frame.columns):
        raise HTTPException(422, "Import columns must include gstin and name; email, phone and contact_person are optional.")
    imported, rejected = 0, []
    for row_number, row in enumerate(frame.fillna("").to_dict(orient="records"), start=2):
        try:
            supplier = suppliers.get_or_create_supplier(db, user, str(row["gstin"]), str(row["name"]))
            if row.get("phone"):
                supplier.phone = str(row["phone"])[:40]
            if row.get("contact_person"):
                supplier.contact_person = str(row["contact_person"])[:255]
            if row.get("email"):
                email = suppliers.normalize_email(str(row["email"]))
                existing = db.scalar(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id, SupplierEmail.email == email))
                if existing is None:
                    db.add(SupplierEmail(supplier_id=supplier.id, email=email, source="import", verified=False))
            imported += 1
        except HTTPException as error:
            rejected.append({"row": row_number, "message": error.detail})
    db.commit()
    return {"imported": imported, "rejected": rejected}


@router.get("/gmail/status")
def gmail_status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return gmail.status(db, user)


@router.get("/gmail/connect")
def gmail_connect(
    account_label: EmailStr | None = None,
    context: GmailOAuthContext = Depends(gmail_oauth_context),
    db: Session = Depends(get_db),
):
    url = gmail.authorization_url(
        db, context.user, context.session_token_hash, str(account_label) if account_label else None
    )
    return RedirectResponse(url, status_code=303)


@router.get("/gmail/callback")
def gmail_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    context: GmailOAuthContext = Depends(gmail_oauth_context),
    db: Session = Depends(get_db),
):
    if error:
        raise HTTPException(400, "Gmail authorization was not completed.")
    if not code or not state:
        raise HTTPException(400, "Gmail callback is missing its authorization code or state.")
    gmail.complete_callback(db, context.user, context.session_token_hash, code, state)
    return RedirectResponse(f"{settings.public_base_url.rstrip('/')}/communication?gmail=connected", status_code=303)


@router.post("/gmail/disconnect", status_code=204)
def gmail_disconnect(user: User = Depends(current_user), db: Session = Depends(get_db)):
    connection = db.scalar(select(GmailConnection).where(GmailConnection.user_id == user.id))
    if connection:
        gmail.revoke_connection(connection)
        db.delete(connection)
        db.commit()


class GenerateIn(BaseModel):
    invoice_id: int
    supplier_email_id: int | None = None


class DraftEdit(BaseModel):
    subject: str = Field(min_length=1, max_length=500)
    body: str = Field(min_length=1, max_length=30000)


@router.post("/communications/generate")
def generate_communication(body: GenerateIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    invoice = db.scalar(select(Invoice).where(Invoice.id == body.invoice_id, Invoice.user_id == user.id))
    if invoice is None:
        raise HTTPException(404, "Invoice not found.")
    return _communication_out(service.generate_draft(db, user, invoice, body.supplier_email_id))


@router.get("/communications/drafts")
def communication_drafts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Communication).where(
        Communication.user_id == user.id,
        Communication.status.in_(["DRAFT", "AWAITING_APPROVAL", "FAILED"]),
    ).order_by(Communication.created_at.desc()))
    return [_communication_out(row) for row in rows]


@router.patch("/communications/{draft_id}")
def edit_draft(draft_id: int, body: DraftEdit, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _communication_out(service.update_draft(db, user, draft_id, body.subject, body.body))


@router.post("/communications/{draft_id}/discard")
def discard_draft(draft_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(Communication).where(Communication.id == draft_id, Communication.user_id == user.id))
    if row is None:
        raise HTTPException(404, "Communication draft not found.")
    if row.status not in {"DRAFT", "AWAITING_APPROVAL", "FAILED"}:
        raise HTTPException(409, "This communication cannot be discarded in its current state.")
    row.status, row.updated_at = "CANCELLED", utcnow()
    db.commit()
    return _communication_out(row)


@router.post("/communications/{draft_id}/send")
def send_draft(draft_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _communication_out(service.send_draft(db, user, draft_id))


@router.get("/communications/history")
def communication_history(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return service.history(db, user)
