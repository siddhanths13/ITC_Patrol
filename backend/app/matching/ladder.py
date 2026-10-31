"""The matching ladder (spec, matching rules). Pure functions: no database, no AI.

Tiers run strongest-clue-first, one pass per tier across all bills, so a GSTR-2B row is only ever
claimed by one bill. A bill steps down a tier only when the clue for the tier above is missing.

A bill whose GSTIN is *readable* but whose invoice is not in the GSTR-2B is never weak-matched on
amount alone (tier 4): the supplier simply has not filed it, and claiming ITC on a guess is worse
than waiting.
"""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from rapidfuzz import fuzz

from app.matching.clean import clean_supplier_name

# Statuses
MATCHED = "matched"
LIKELY = "likely_match"
MISMATCH = "mismatch"
PENDING = "pending"
MISSING = "missing"
ITC_BLOCKED = "itc_blocked"
NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True)
class Bill:
    id: int
    gstin: str | None  # None when unreadable or failing the checksum
    name: str | None
    inv_clean: str | None  # None when unreadable
    date: date | None
    total: Decimal | None
    tax: Decimal | None  # igst + cgst + sgst, None when not read


@dataclass(frozen=True)
class Row:
    id: int
    gstin: str
    name: str
    inv_clean: str
    date: date
    total: Decimal
    tax: Decimal
    itc: bool


@dataclass(frozen=True)
class Tolerances:
    amount: Decimal = Decimal("1.00")
    days: int = 7
    name_pct: int = 85


@dataclass
class Diff:
    field: str
    bill: str
    gstr2b: str
    same: bool


@dataclass
class Outcome:
    bill_id: int
    status: str
    tier: str  # "1", "1b", "2", "3", "4", "5" or "-" when the bill was never compared
    row_id: int | None = None
    score: float | None = None
    candidates: list[int] = field(default_factory=list)
    diffs: list[Diff] = field(default_factory=list)
    explanation: str = ""
    suggested_gstin: str | None = None


def diffs_for(bill: Bill, row: Row, tol: Tolerances) -> list[Diff]:
    out = [
        Diff("invoice date", str(bill.date), str(row.date), bill.date == row.date),
        Diff("invoice total", str(bill.total), str(row.total), bill.total is not None and abs(bill.total - row.total) <= tol.amount),
    ]
    if bill.tax is not None:
        out.append(Diff("tax amount", str(bill.tax), str(row.tax), abs(bill.tax - row.tax) <= tol.amount))
    return out


def amounts_ok(bill: Bill, row: Row, tol: Tolerances) -> bool:
    if bill.total is None or abs(bill.total - row.total) > tol.amount:
        return False
    return bill.tax is None or abs(bill.tax - row.tax) <= tol.amount


def within_days(bill: Bill, row: Row, tol: Tolerances) -> bool:
    return bill.date is not None and abs((bill.date - row.date).days) <= tol.days


def _unreadable(bill: Bill) -> bool:
    return bill.total is None or bill.date is None


def match_all(
    bills: list[Bill],
    rows: list[Row],
    tol: Tolerances,
    claimed: set[int] | None = None,
    rejected: dict[int, set[int]] | None = None,
    not_found: str = PENDING,
) -> dict[int, Outcome]:
    """Match every bill against rows. `claimed` rows are off limits; `rejected` maps bill -> rows the owner refused."""
    claimed = set(claimed or ())
    rejected = rejected or {}
    out: dict[int, Outcome] = {}

    def free(bill: Bill) -> list[Row]:
        return [r for r in rows if r.id not in claimed and r.id not in rejected.get(bill.id, ())]

    def pending() -> list[Bill]:
        return [b for b in bills if b.id not in out]

    for b in pending():
        if _unreadable(b):
            out[b.id] = Outcome(b.id, NEEDS_REVIEW, "-", explanation="The bill could not be read fully (total or date missing). Please correct the fields.")

    # Tier 1 / 1b: GSTIN + invoice number
    for b in pending():
        if not (b.gstin and b.inv_clean):
            continue
        same = [r for r in free(b) if r.gstin == b.gstin and r.inv_clean == b.inv_clean]
        if not same:
            continue
        exact = [r for r in same if r.date == b.date and amounts_ok(b, r, tol)]
        if exact:
            r = exact[0]
            claimed.add(r.id)
            if r.itc:
                out[b.id] = Outcome(b.id, MATCHED, "1", r.id, 100.0, diffs=diffs_for(b, r, tol),
                                    explanation="GSTIN, invoice number and date agree and the amounts are within tolerance.")
            else:
                out[b.id] = Outcome(b.id, ITC_BLOCKED, "1", r.id, 100.0, diffs=diffs_for(b, r, tol),
                                    explanation="Found in GSTR-2B, but ITC is not available for this invoice.")
        else:
            r = min(same, key=lambda x: (x.date != b.date, abs(x.total - (b.total or Decimal(0))), x.id))
            claimed.add(r.id)
            ds = diffs_for(b, r, tol)
            bad = ", ".join(d.field for d in ds if not d.same)
            out[b.id] = Outcome(b.id, MISMATCH, "1b", r.id, 100.0, diffs=ds,
                                explanation=f"Found by GSTIN and invoice number, but the {bad} differ from GSTR-2B.")

    def likely_or_review(b: Bill, cands: list[Row], tier: str, why: str, scores: dict[int, float] | None = None) -> None:
        if len(cands) == 1:
            r = cands[0]
            claimed.add(r.id)
            out[b.id] = Outcome(b.id, LIKELY, tier, r.id, (scores or {}).get(r.id), diffs=diffs_for(b, r, tol),
                                explanation=why, suggested_gstin=None if b.gstin else r.gstin)
        else:
            out[b.id] = Outcome(b.id, NEEDS_REVIEW, tier, candidates=[r.id for r in cands],
                                explanation=f"{len(cands)} GSTR-2B rows fit this bill ({why}). Please choose.")

    # Tier 2: GSTIN readable, invoice number unreadable
    for b in pending():
        if b.gstin and not b.inv_clean:
            cands = [r for r in free(b) if r.gstin == b.gstin and amounts_ok(b, r, tol) and within_days(b, r, tol)]
            if cands:
                likely_or_review(b, cands, "2", "same GSTIN, amount within tolerance, date within the window; invoice number unreadable")

    # Tier 3: GSTIN unreadable -> supplier name + amount + date
    for b in pending():
        if b.gstin or not b.name:
            continue
        mine = clean_supplier_name(b.name)
        scores = {r.id: fuzz.token_sort_ratio(mine, clean_supplier_name(r.name)) for r in free(b)}
        cands = [r for r in free(b) if scores[r.id] >= tol.name_pct and amounts_ok(b, r, tol) and within_days(b, r, tol)]
        if cands:
            likely_or_review(b, cands, "3", "supplier name similar, amount within tolerance, date within the window; GSTIN unreadable", scores)

    # Tier 4: GSTIN unreadable and no name match -> amount + date window across all suppliers
    for b in pending():
        if b.gstin:
            continue
        cands = [r for r in free(b) if amounts_ok(b, r, tol) and within_days(b, r, tol)]
        if cands:
            likely_or_review(b, cands, "4", "weak match: only amount and date agree")

    # Tier 5: nothing found
    for b in pending():
        out[b.id] = Outcome(b.id, not_found, "5", explanation="Not found in this GSTR-2B." + (
            " Still absent after a recheck." if not_found == MISSING else " It will be rechecked against next month's GSTR-2B."))
    return out
