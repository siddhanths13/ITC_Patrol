"""Runs the ladder against stored bills and GSTR-2B rows, and keeps Match rows up to date."""
import json
from dataclasses import asdict
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import gstin as gstin_mod
from app.config import settings
from app.db import utcnow
from app.matching import ladder as L
from app.matching.clean import clean_invoice_no
from app.models import Gstr2bRow, Gstr2bUpload, Invoice, Match, MatchRejection, User

ZERO = Decimal("0.00")


def tolerances() -> L.Tolerances:
    return L.Tolerances(Decimal(str(settings.amount_tolerance_rupees)), settings.date_window_days, settings.name_similarity_pct)


def to_bill(inv: Invoice) -> L.Bill:
    # A GSTIN that fails the checksum counts as unreadable, so it can never anchor a match.
    usable = inv.supplier_gstin if inv.supplier_gstin and gstin_mod.validate(inv.supplier_gstin) is None else None
    taxes = [t for t in (inv.igst, inv.cgst, inv.sgst) if t is not None]
    return L.Bill(
        id=inv.id,
        gstin=usable,
        name=inv.supplier_name,
        inv_clean=inv.invoice_no_clean or (clean_invoice_no(inv.invoice_no) if inv.invoice_no else None),
        date=inv.invoice_date,
        total=inv.total,
        tax=sum(taxes, ZERO) if taxes else None,
    )


def to_row(r: Gstr2bRow) -> L.Row:
    return L.Row(r.id, r.supplier_gstin, r.supplier_name, r.invoice_no_clean, r.invoice_date, r.invoice_value,
                 r.igst + r.cgst + r.sgst + r.cess, r.itc_available)


def detail_json(o: L.Outcome) -> str:
    return json.dumps(
        {
            "explanation": o.explanation,
            "compared": [asdict(d) for d in o.diffs],
            "candidates": o.candidates,
            "suggested_gstin": o.suggested_gstin,
        }
    )


def _rejections(db: Session, user: User, invoice_ids: list[int]) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for rej in db.scalars(select(MatchRejection).where(MatchRejection.user_id == user.id, MatchRejection.invoice_id.in_(invoice_ids))):
        out.setdefault(rej.invoice_id, set()).add(rej.gstr2b_row_id)
    return out


def _store(db: Session, user: User, outcomes: dict[int, L.Outcome]) -> None:
    now = utcnow()
    for o in outcomes.values():
        db.add(Match(user_id=user.id, invoice_id=o.bill_id, gstr2b_row_id=o.row_id, tier=o.tier, score=o.score,
                     status=o.status, owner_confirmed=None, detail=detail_json(o), checked_at=now))


def run_matching(db: Session, user: User, month: str) -> None:
    """Recompute `month` and then every later uploaded month in order, so rechecks stay consistent (C7, D8)."""
    later = db.scalars(
        select(Gstr2bUpload.month).where(Gstr2bUpload.user_id == user.id, Gstr2bUpload.month > month).order_by(Gstr2bUpload.month)
    )
    for m in [month, *later]:
        _run_month(db, user, m)


def _run_month(db: Session, user: User, month: str) -> None:
    """Match `month`'s bills against `month`'s GSTR-2B, then recheck earlier pending/missing bills against it."""
    if db.scalar(select(Gstr2bUpload.id).where(Gstr2bUpload.user_id == user.id, Gstr2bUpload.month == month)) is None:
        return
    rows = list(db.scalars(select(Gstr2bRow).where(Gstr2bRow.user_id == user.id, Gstr2bRow.month == month)))
    row_ids = {r.id for r in rows}
    ladder_rows = [to_row(r) for r in rows]

    # Owner-confirmed pairs stay as they are.
    confirmed = [
        m for m in db.scalars(select(Match).where(Match.user_id == user.id, Match.owner_confirmed.is_(True)))
        if m.gstr2b_row_id in row_ids
    ]
    locked_inv = {m.invoice_id for m in confirmed}
    locked_rows = {m.gstr2b_row_id for m in confirmed}

    current = list(db.scalars(select(Invoice).where(Invoice.user_id == user.id, Invoice.month == month, Invoice.id.not_in(locked_inv))))
    earlier = [
        inv
        for inv in db.scalars(select(Invoice).where(Invoice.user_id == user.id, Invoice.month < month))
        if (m := db.scalar(select(Match).where(Match.invoice_id == inv.id))) is None or m.status in (L.PENDING, L.MISSING)
    ]
    recompute = {i.id for i in current} | {i.id for i in earlier}

    # Rows already used by bills we are not recomputing (e.g. earlier bills resolved in a previous run).
    external = {
        m.gstr2b_row_id
        for m in db.scalars(select(Match).where(Match.user_id == user.id, Match.gstr2b_row_id.in_(row_ids)))
        if m.invoice_id not in recompute
    } | locked_rows

    if recompute:
        db.execute(delete(Match).where(Match.invoice_id.in_(recompute)))
    tol = tolerances()
    rej = _rejections(db, user, list(recompute))

    first = L.match_all([to_bill(i) for i in current], ladder_rows, tol, claimed=external, rejected=rej)
    used = {o.row_id for o in first.values() if o.row_id}
    second = L.match_all([to_bill(i) for i in earlier], ladder_rows, tol, claimed=external | used, rejected=rej, not_found=L.MISSING)
    _store(db, user, first)
    _store(db, user, second)
    db.commit()


def reset_month_rows(db: Session, user: User, month: str) -> None:
    """Call before replacing a month's GSTR-2B rows: drops every match that points at the old rows."""
    old = select(Gstr2bRow.id).where(Gstr2bRow.user_id == user.id, Gstr2bRow.month == month)
    db.execute(delete(Match).where(Match.user_id == user.id, Match.gstr2b_row_id.in_(old)))
    db.execute(delete(MatchRejection).where(MatchRejection.user_id == user.id, MatchRejection.gstr2b_row_id.in_(old)))
    # This month's own bills are recomputed from scratch against the new rows.
    mine = select(Invoice.id).where(Invoice.user_id == user.id, Invoice.month == month)
    db.execute(delete(Match).where(Match.user_id == user.id, Match.invoice_id.in_(mine)))


def is_claimable(status: str, confirmed: bool | None, itc_available: bool | None) -> bool:
    """Matched counts at once; a likely match only after the owner confirms. ITC must be available."""
    if status == L.MATCHED:
        return True
    return status == L.LIKELY and confirmed is True and itc_available is True


def confirm(db: Session, user: User, match: Match) -> None:
    match.owner_confirmed = True
    db.commit()


def reject(db: Session, user: User, match: Match) -> None:
    row = db.get(Gstr2bRow, match.gstr2b_row_id) if match.gstr2b_row_id else None
    if row is None:
        return
    db.add(MatchRejection(user_id=user.id, invoice_id=match.invoice_id, gstr2b_row_id=row.id))
    match.status, match.gstr2b_row_id, match.owner_confirmed = L.PENDING, None, None  # freed, so run_matching rechecks it
    db.commit()
    run_matching(db, user, row.month)
