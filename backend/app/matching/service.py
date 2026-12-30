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
from app.models import CrossPeriodResolution, Gstr2bRow, Gstr2bUpload, Invoice, Match, MatchRejection, User

ZERO = Decimal("0.00")


def tolerances() -> L.Tolerances:
    return L.Tolerances(Decimal(str(settings.amount_tolerance_rupees)), settings.date_window_days, settings.name_similarity_pct)


def to_bill(inv: Invoice) -> L.Bill:
    # A GSTIN that fails the checksum counts as unreadable, so it can never anchor a match.
    usable = inv.supplier_gstin if inv.supplier_gstin and gstin_mod.validate(inv.supplier_gstin) is None else None
    taxes = [t for t in (inv.igst, inv.cgst, inv.sgst, inv.cess) if t is not None]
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


def _resolution_row(inv: Invoice, rows: list[Gstr2bRow], claimed: set[int]) -> Gstr2bRow | None:
    """Return a later-period row only when all stable invoice identifiers and available amounts agree."""
    if not (inv.supplier_gstin and inv.invoice_no_clean and inv.invoice_date and inv.taxable is not None and inv.total is not None):
        return None
    if gstin_mod.validate(inv.supplier_gstin) is not None:
        return None
    tolerance = tolerances().amount
    taxes = {"igst": inv.igst, "cgst": inv.cgst, "sgst": inv.sgst, "cess": inv.cess}
    candidates = []
    for row in rows:
        if row.id in claimed:
            continue
        if (row.supplier_gstin, row.invoice_no_clean, row.invoice_date) != (
            inv.supplier_gstin, inv.invoice_no_clean, inv.invoice_date
        ):
            continue
        if abs(inv.total - row.invoice_value) > tolerance or abs(inv.taxable - row.taxable) > tolerance:
            continue
        if any(value is not None and abs(value - getattr(row, name)) > tolerance for name, value in taxes.items()):
            continue
        candidates.append(row)
    return min(candidates, key=lambda row: row.id) if candidates else None


def _resolution_evidence(inv: Invoice, match: Match | None, old_row: Gstr2bRow | None, row: Gstr2bRow) -> str:
    old_detail = json.loads(match.detail) if match and match.detail else {}
    return json.dumps(
        {
            "invoice": {
                "supplier_gstin": inv.supplier_gstin,
                "invoice_no": inv.invoice_no,
                "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
                "taxable": str(inv.taxable) if inv.taxable is not None else None,
                "total": str(inv.total) if inv.total is not None else None,
            },
            "original": {
                "month": inv.month,
                "status": match.status if match else L.PENDING,
                "match_id": match.id if match else None,
                "gstr2b_total": str(old_row.invoice_value) if old_row else None,
                "detail": old_detail,
            },
            "correction": {
                "month": row.month,
                "row_id": row.id,
                "supplier_gstin": row.supplier_gstin,
                "invoice_no": row.invoice_no,
                "invoice_date": row.invoice_date.isoformat(),
                "taxable": str(row.taxable),
                "igst": str(row.igst),
                "cgst": str(row.cgst),
                "sgst": str(row.sgst),
                "cess": str(row.cess),
                "total": str(row.invoice_value),
                "itc_available": row.itc_available,
                "irn": row.irn,
            },
            "criteria": ["supplier_gstin", "invoice_no", "invoice_date", "taxable", "taxes", "invoice_total"],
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
    existing_resolutions = list(
        db.scalars(select(CrossPeriodResolution).where(CrossPeriodResolution.user_id == user.id))
    )
    resolved_invoice_ids = {resolution.invoice_id for resolution in existing_resolutions}
    resolved_row_ids = {resolution.resolution_gstr2b_row_id for resolution in existing_resolutions if resolution.resolution_gstr2b_row_id}

    # Owner-confirmed pairs stay as they are.
    confirmed = [
        m for m in db.scalars(select(Match).where(Match.user_id == user.id, Match.owner_confirmed.is_(True)))
        if m.gstr2b_row_id in row_ids
    ]
    locked_inv = {m.invoice_id for m in confirmed}
    locked_rows = {m.gstr2b_row_id for m in confirmed}

    current_query = select(Invoice).where(Invoice.user_id == user.id, Invoice.month == month)
    if locked_inv:
        current_query = current_query.where(Invoice.id.not_in(locked_inv))
    if resolved_invoice_ids:
        current_query = current_query.where(Invoice.id.not_in(resolved_invoice_ids))
    current = list(db.scalars(current_query))
    earlier = [
        inv
        for inv in db.scalars(select(Invoice).where(Invoice.user_id == user.id, Invoice.month < month))
        if inv.id not in resolved_invoice_ids
        and ((m := db.scalar(select(Match).where(Match.invoice_id == inv.id))) is None
             or m.status in (L.PENDING, L.MISSING, L.MISMATCH))
    ]
    earlier_unresolved = [
        inv for inv in earlier
        if (m := db.scalar(select(Match).where(Match.invoice_id == inv.id))) is None
        or m.status in (L.PENDING, L.MISSING)
    ]
    recompute = {i.id for i in current} | {i.id for i in earlier_unresolved}

    # Rows already used by bills we are not recomputing (e.g. earlier bills resolved in a previous run).
    external = {
        m.gstr2b_row_id
        for m in db.scalars(select(Match).where(Match.user_id == user.id, Match.gstr2b_row_id.in_(row_ids)))
        if m.invoice_id not in recompute
    } | locked_rows | (resolved_row_ids & row_ids)

    tol = tolerances()
    rej = _rejections(db, user, list(recompute))

    first = L.match_all([to_bill(i) for i in current], ladder_rows, tol, claimed=external, rejected=rej)
    claimed = external | locked_rows | {o.row_id for o in first.values() if o.row_id}

    resolved_now: set[int] = set()
    for inv in earlier:
        row = _resolution_row(inv, rows, claimed)
        if row is None:
            continue
        match = db.scalar(select(Match).where(Match.invoice_id == inv.id))
        old_row = db.get(Gstr2bRow, match.gstr2b_row_id) if match and match.gstr2b_row_id else None
        db.add(
            CrossPeriodResolution(
                user_id=user.id,
                invoice_id=inv.id,
                original_match_id=match.id if match else None,
                resolution_gstr2b_row_id=row.id,
                source_month=inv.month,
                source_status=match.status if match else L.PENDING,
                resolution_month=month,
                resolved_at=utcnow(),
                evidence=_resolution_evidence(inv, match, old_row, row),
            )
        )
        claimed.add(row.id)
        resolved_now.add(inv.id)

    second_bills = [inv for inv in earlier_unresolved if inv.id not in resolved_now]
    second = L.match_all([to_bill(i) for i in second_bills], ladder_rows, tol, claimed=claimed, rejected=rej, not_found=L.MISSING)
    recompute.difference_update(resolved_now)
    if recompute:
        db.execute(delete(Match).where(Match.invoice_id.in_(recompute)))
    _store(db, user, first)
    _store(db, user, second)
    db.commit()
    from app.communications.service import cancel_resolved_drafts, prepare_drafts_for_month

    cancel_resolved_drafts(db, user, resolved_now)
    prepare_drafts_for_month(db, user, month)


def reset_month_rows(db: Session, user: User, month: str) -> None:
    """Call before replacing a month's GSTR-2B rows: drops every match that points at the old rows."""
    old = select(Gstr2bRow.id).where(Gstr2bRow.user_id == user.id, Gstr2bRow.month == month)
    resolved = select(CrossPeriodResolution.invoice_id).where(CrossPeriodResolution.user_id == user.id)
    db.execute(delete(Match).where(Match.user_id == user.id, Match.gstr2b_row_id.in_(old), Match.invoice_id.not_in(resolved)))
    db.execute(delete(MatchRejection).where(MatchRejection.user_id == user.id, MatchRejection.gstr2b_row_id.in_(old)))
    # This month's own bills are recomputed from scratch against the new rows.
    mine = select(Invoice.id).where(Invoice.user_id == user.id, Invoice.month == month, Invoice.id.not_in(resolved))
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
