import json
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import gstin as gstin_mod
from app.db import utcnow
from app.matching import ladder as L
from app.models import Communication, CrossPeriodResolution, Gstr2bRow, Invoice, Match, Supplier, SupplierEmail, User
from app.communications import gmail, suppliers


def _money(value: Decimal | None) -> str | None:
    return f"Rs. {value:,.2f}" if value is not None else None


def _invoice_fields(invoice: Invoice) -> list[str]:
    fields = [
        ("Supplier", invoice.supplier_name),
        ("Supplier GSTIN", invoice.supplier_gstin),
        ("Invoice number", invoice.invoice_no),
        ("Invoice date", invoice.invoice_date.isoformat() if invoice.invoice_date else None),
        ("Taxable value", _money(invoice.taxable)),
        ("CGST", _money(invoice.cgst)),
        ("SGST", _money(invoice.sgst)),
        ("IGST", _money(invoice.igst)),
        ("Cess", _money(invoice.cess)),
        ("Total invoice amount", _money(invoice.total)),
    ]
    return [f"{name}: {value}" for name, value in fields if value is not None]


def _message(invoice: Invoice, match: Match, row: Gstr2bRow | None) -> tuple[str, str, str]:
    if match.status == L.MISMATCH and row is None:
        raise HTTPException(409, "The mismatched GSTR-2B evidence is unavailable; no email was drafted.")
    if match.status == L.MISMATCH:
        subject = f"Please review GSTR-2B details for invoice {invoice.invoice_no or invoice.original_name}"
        differences = []
        comparisons = [
            ("Invoice total", invoice.total, row.invoice_value),
            ("Taxable value", invoice.taxable, row.taxable),
            ("IGST", invoice.igst, row.igst),
            ("CGST", invoice.cgst, row.cgst),
            ("SGST", invoice.sgst, row.sgst),
            ("Cess", invoice.cess, row.cess),
        ]
        for label, invoice_value, reported_value in comparisons:
            if invoice_value is not None and reported_value is not None and invoice_value != reported_value:
                differences.append(
                    f"- {label}: purchase invoice {_money(invoice_value)}; GSTR-2B {_money(reported_value)}; "
                    f"difference {_money(invoice_value - reported_value)} (invoice minus reported)."
                )
        body = [
            f"Dear {invoice.supplier_name or 'Supplier'},",
            "",
            "We are reconciling our purchase records and noticed differences between our invoice and the information reported in GSTR-2B.",
            "",
            *_invoice_fields(invoice),
            f"GSTR-2B period: {invoice.month}",
            "GSTR-2B reported amount: " + (_money(row.invoice_value) or "Not available"),
            "",
            "Differences identified from the stored invoice and GSTR-2B record:",
            *(differences or ["- Please verify the reported invoice details against your records."]),
            "",
            "Could you please verify the information reported in GSTR-1/IFF and make any necessary correction? Please let us know once it has been reviewed.",
            "",
            "Thank you,",
            "Accounts Team",
        ]
        return subject, "\n".join(body), "mismatch"

    subject = f"Please verify invoice reporting for {invoice.invoice_no or invoice.original_name}"
    body = [
        f"Dear {invoice.supplier_name or 'Supplier'},",
        "",
        "We could not find the following purchase invoice in the GSTR-2B period uploaded for reconciliation.",
        "",
        *_invoice_fields(invoice),
        f"GSTR-2B period checked: {invoice.month}",
        "",
        "Could you please verify whether this invoice was correctly reported in GSTR-1/IFF for the relevant period? If it was reported, please check the invoice details and let us know whether a correction is needed.",
        "",
        "Thank you,",
        "Accounts Team",
    ]
    return subject, "\n".join(body), "missing"


def _owned_email(db: Session, user: User, supplier: Supplier, email_id: int | None) -> SupplierEmail:
    records = list(db.scalars(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id).order_by(SupplierEmail.id)))
    if email_id is not None:
        selected = next((record for record in records if record.id == email_id), None)
        if selected is None:
            raise HTTPException(404, "Supplier email not found.")
        if not selected.verified:
            raise HTTPException(409, "Verify this supplier email before generating an email draft.")
        return selected
    verified = [record for record in records if record.verified]
    if len(verified) > 1:
        raise HTTPException(409, {"message": "Choose the correct verified supplier email.", "emails": [{"id": e.id, "email": e.email} for e in verified]})
    if not verified:
        if records:
            raise HTTPException(409, "Verify a supplier email before preparing a sendable draft.")
        raise HTTPException(409, "Add a supplier email address before preparing a draft.")
    return verified[0]


def generate_draft(
    db: Session,
    user: User,
    invoice: Invoice,
    supplier_email_id: int | None = None,
    match: Match | None = None,
) -> Communication:
    if not invoice.supplier_gstin or gstin_mod.validate(invoice.supplier_gstin) is not None:
        raise HTTPException(409, "A valid supplier GSTIN is needed to identify the supplier safely.")
    resolution = db.scalar(select(CrossPeriodResolution.id).where(
        CrossPeriodResolution.user_id == user.id, CrossPeriodResolution.invoice_id == invoice.id
    ))
    if resolution:
        raise HTTPException(409, "This discrepancy is already resolved; no follow-up email will be created.")
    match = match or db.scalar(select(Match).where(Match.invoice_id == invoice.id, Match.user_id == user.id))
    if match is None:
        if db.scalar(select(Gstr2bRow.id).where(
            Gstr2bRow.user_id == user.id,
            Gstr2bRow.supplier_gstin == invoice.supplier_gstin,
            Gstr2bRow.invoice_no_clean == invoice.invoice_no_clean,
        )):
            raise HTTPException(409, "This invoice appears in GSTR-2B; resolve its match before contacting the supplier.")
        match = Match(
            user_id=user.id,
            invoice_id=invoice.id,
            gstr2b_row_id=None,
            tier="5",
            score=None,
            status=L.MISSING,
            owner_confirmed=None,
            detail=json.dumps({"explanation": "No matching GSTR-2B record was found."}),
            checked_at=utcnow(),
        )
        db.add(match)
        db.flush()
    if match.status not in (L.MISMATCH, L.MISSING, L.PENDING):
        raise HTTPException(409, "This invoice has no open missing or mismatched discrepancy.")
    supplier = db.scalar(select(Supplier).where(Supplier.user_id == user.id, Supplier.gstin == invoice.supplier_gstin))
    if supplier is None:
        supplier = suppliers.get_or_create_supplier(db, user, invoice.supplier_gstin, invoice.supplier_name or "")
    selected_email = _owned_email(db, user, supplier, supplier_email_id)
    row = db.get(Gstr2bRow, match.gstr2b_row_id) if match.gstr2b_row_id else None
    subject, body, discrepancy_type = _message(invoice, match, row)
    key = f"invoice:{invoice.id}:period:{invoice.month}:{discrepancy_type}"
    existing = db.scalar(select(Communication).where(Communication.user_id == user.id, Communication.idempotency_key == key))
    if existing:
        if supplier_email_id is not None and existing.status in {"DRAFT", "AWAITING_APPROVAL"}:
            existing.supplier_email = selected_email.email
            existing.updated_at = utcnow()
            db.commit()
            db.refresh(existing)
        return existing
    communication = Communication(
        user_id=user.id,
        supplier_id=supplier.id,
        invoice_id=invoice.id,
        original_match_id=match.id,
        gstr2b_row_id=match.gstr2b_row_id,
        supplier_gstin=supplier.gstin,
        supplier_email=selected_email.email,
        discrepancy_type=discrepancy_type,
        discrepancy_period=invoice.month,
        idempotency_key=key,
        subject=subject,
        body=body,
        status="AWAITING_APPROVAL",
    )
    db.add(communication)
    db.commit()
    db.refresh(communication)
    return communication


def prepare_drafts_for_month(db: Session, user: User, month: str) -> int:
    created_or_existing = 0
    invoices = db.scalars(select(Invoice).where(Invoice.user_id == user.id, Invoice.month == month).order_by(Invoice.id))
    for invoice in invoices:
        match = db.scalar(select(Match).where(Match.user_id == user.id, Match.invoice_id == invoice.id))
        if match is None or match.status not in (L.MISMATCH, L.MISSING, L.PENDING):
            continue
        supplier = db.scalar(select(Supplier).where(Supplier.user_id == user.id, Supplier.gstin == invoice.supplier_gstin)) if invoice.supplier_gstin else None
        if supplier is None:
            continue
        emails = list(db.scalars(select(SupplierEmail).where(SupplierEmail.supplier_id == supplier.id, SupplierEmail.verified.is_(True))))
        if len(emails) != 1:
            continue
        try:
            generate_draft(db, user, invoice, emails[0].id, match)
            created_or_existing += 1
        except HTTPException:
            continue
    return created_or_existing


def cancel_resolved_drafts(db: Session, user: User, invoice_ids: set[int]) -> None:
    if not invoice_ids:
        return
    drafts = db.scalars(select(Communication).where(
        Communication.user_id == user.id,
        Communication.invoice_id.in_(invoice_ids),
        Communication.status.in_(["DRAFT", "AWAITING_APPROVAL", "FAILED"]),
    ))
    for draft in drafts:
        draft.status = "CANCELLED"
        draft.updated_at = utcnow()
    db.commit()


def update_draft(db: Session, user: User, draft_id: int, subject: str, body: str) -> Communication:
    draft = db.scalar(select(Communication).where(Communication.id == draft_id, Communication.user_id == user.id))
    if draft is None:
        raise HTTPException(404, "Communication draft not found.")
    if draft.status != "AWAITING_APPROVAL":
        raise HTTPException(409, "Only an awaiting-approval draft can be edited.")
    if not subject.strip() or not body.strip():
        raise HTTPException(422, "Subject and body cannot be blank.")
    draft.subject, draft.body, draft.updated_at = subject.strip()[:500], body.strip(), utcnow()
    db.commit()
    db.refresh(draft)
    return draft


def send_draft(db: Session, user: User, draft_id: int) -> Communication:
    draft = db.scalar(select(Communication).where(Communication.id == draft_id, Communication.user_id == user.id))
    if draft is None:
        raise HTTPException(404, "Communication draft not found.")
    if draft.status == "SENT" or draft.gmail_message_id:
        raise HTTPException(409, "This email has already been sent.")
    if draft.status not in {"AWAITING_APPROVAL", "FAILED"}:
        raise HTTPException(409, f"This email cannot be sent while its status is {draft.status}.")
    recipient = suppliers.normalize_email(draft.supplier_email)
    changed = db.execute(
        update(Communication)
        .where(
            Communication.id == draft.id,
            Communication.user_id == user.id,
            Communication.status == draft.status,
            Communication.gmail_message_id.is_(None),
        )
        .values(status="SENDING", approved_by=user.id, approved_at=utcnow(), updated_at=utcnow())
    ).rowcount
    db.commit()
    if not changed:
        raise HTTPException(409, "This email is already being sent or has already been sent.")
    db.refresh(draft)
    try:
        message_id = gmail.send_message(db, user, recipient, draft.subject, draft.body)
    except HTTPException:
        draft.status = "FAILED"
        draft.updated_at = utcnow()
        db.commit()
        raise
    draft.status = "SENT"
    draft.gmail_message_id = message_id
    draft.sent_at = utcnow()
    draft.updated_at = utcnow()
    db.commit()
    db.refresh(draft)
    return draft


def history(db: Session, user: User) -> list[dict]:
    rows = list(db.scalars(select(Communication).where(Communication.user_id == user.id).order_by(Communication.created_at.desc())))
    result = []
    for communication in rows:
        resolution = db.scalar(select(CrossPeriodResolution).where(
            CrossPeriodResolution.user_id == user.id, CrossPeriodResolution.invoice_id == communication.invoice_id
        ))
        result.append({
            "id": communication.id,
            "supplier_gstin": communication.supplier_gstin,
            "supplier_email": communication.supplier_email,
            "invoice_id": communication.invoice_id,
            "subject": communication.subject,
            "body": communication.body,
            "gmail_message_id": communication.gmail_message_id,
            "created_at": communication.created_at.isoformat(),
            "sent_at": communication.sent_at.isoformat() if communication.sent_at else None,
            "status": communication.status,
            "approved_by": communication.approved_by,
            "approved_at": communication.approved_at.isoformat() if communication.approved_at else None,
            "discrepancy_type": communication.discrepancy_type,
            "discrepancy_period": communication.discrepancy_period,
            "resolution": json.loads(resolution.evidence) if resolution else None,
        })
    return result
