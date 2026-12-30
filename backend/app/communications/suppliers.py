import re
from email_validator import validate_email
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import gstin as gstin_mod
from app.db import utcnow
from app.models import Supplier, SupplierEmail, User


def normalize_email(value: str) -> str:
    try:
        return validate_email(value.strip(), check_deliverability=False).normalized.lower()
    except Exception as error:
        raise HTTPException(422, "Enter a valid supplier email address.") from error


def get_or_create_supplier(db: Session, user: User, supplier_gstin: str, name: str) -> Supplier:
    clean = gstin_mod.normalize(supplier_gstin)
    if error := gstin_mod.validate(clean):
        raise HTTPException(422, error)
    supplier = db.scalar(select(Supplier).where(Supplier.user_id == user.id, Supplier.gstin == clean))
    if supplier is None:
        supplier = Supplier(user_id=user.id, gstin=clean, name=(name.strip() or clean)[:255])
        db.add(supplier)
        db.flush()
    elif name.strip() and (not supplier.name or supplier.name == supplier.gstin):
        supplier.name = name.strip()[:255]
        supplier.updated_at = utcnow()
    return supplier


def save_extracted_email(db: Session, user: User, gstin: str | None, name: str | None, email: str | None) -> None:
    if not gstin or not email or gstin_mod.validate(gstin) is not None:
        return
    try:
        normalized = normalize_email(email)
    except HTTPException:
        return
    supplier = get_or_create_supplier(db, user, gstin, name or "")
    existing = db.scalar(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id, SupplierEmail.email == normalized))
    if existing is None:
        db.add(SupplierEmail(supplier_id=supplier.id, email=normalized, source="invoice", verified=False))


def mark_verified(db: Session, user: User, email_record: SupplierEmail) -> None:
    supplier = db.get(Supplier, email_record.supplier_id)
    if supplier is None or supplier.user_id != user.id:
        raise HTTPException(404, "Supplier email not found.")
    email_record.verified = True
    email_record.verified_at = utcnow()
    db.commit()
