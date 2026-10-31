from datetime import date
from decimal import Decimal as D

from app.matching import ladder as L

TOL = L.Tolerances()
G1, G2 = "27AABCE1234F1Z5", "27AAAFS5678K1Z0"


def bill(id=1, gstin=G1, name="Eastern Office Supplies", inv="EOMH7731", dt=date(2026, 9, 3), total="11800", tax="1800"):
    return L.Bill(id, gstin, name, inv, dt, D(total) if total is not None else None, D(tax) if tax is not None else None)


def row(id=10, gstin=G1, name="Eastern Office Supplies Pvt Ltd", inv="EOMH7731", dt=date(2026, 9, 3), total="11800", tax="1800", itc=True):
    return L.Row(id, gstin, name, inv, dt, D(total), D(tax), itc)


def one(bills, rows, **kw):
    return L.match_all(bills, rows, TOL, **kw)


def test_tier1_matched():
    o = one([bill()], [row()])[1]
    assert (o.status, o.tier, o.row_id) == (L.MATCHED, "1", 10)


def test_tier1_amount_within_one_rupee():
    assert one([bill(total="11800.90")], [row()])[1].status == L.MATCHED
    assert one([bill(total="11802")], [row()])[1].status == L.MISMATCH


def test_tier1_itc_blocked():
    o = one([bill()], [row(itc=False)])[1]
    assert o.status == L.ITC_BLOCKED and o.tier == "1"


def test_tier1b_mismatch_shows_both_values():
    o = one([bill(total="8260", tax="1260")], [row(total="7670", tax="1170")])[1]
    assert o.status == L.MISMATCH and o.tier == "1b"
    totals = {d.field: d for d in o.diffs}["invoice total"]
    assert (totals.bill, totals.gstr2b, totals.same) == ("8260", "7670", False)


def test_tier1b_date_differs():
    o = one([bill(dt=date(2026, 9, 5))], [row()])[1]
    assert o.status == L.MISMATCH and "invoice date" in o.explanation


def test_tier2_invoice_number_unreadable_single_candidate():
    o = one([bill(inv=None, dt=date(2026, 9, 6))], [row()])[1]
    assert (o.status, o.tier) == (L.LIKELY, "2")


def test_tier2_several_candidates_needs_review():
    rows = [row(10, inv="A1"), row(11, inv="A2")]
    o = one([bill(inv=None)], rows)[1]
    assert o.status == L.NEEDS_REVIEW and sorted(o.candidates) == [10, 11]


def test_tier3_gstin_unreadable_name_match_suggests_gstin():
    o = one([bill(gstin=None, inv=None, name="Eastern Office Supplies")], [row()])[1]
    assert (o.status, o.tier, o.suggested_gstin) == (L.LIKELY, "3", G1)
    assert o.score >= 85


def test_tier3_dissimilar_name_falls_to_tier4_weak():
    o = one([bill(gstin=None, inv=None, name="Totally Different Co")], [row()])[1]
    assert (o.status, o.tier) == (L.LIKELY, "4")


def test_tier4_several_candidates_needs_review():
    rows = [row(10, gstin=G1, inv="A"), row(11, gstin=G2, inv="B", name="Other")]
    o = one([bill(gstin=None, inv=None, name=None)], rows)[1]
    assert o.status == L.NEEDS_REVIEW and o.tier == "4"


def test_readable_gstin_never_weak_matched_on_amount():
    # Supplier G2 never filed this invoice; a G1 row with the same amount must not absorb it.
    o = one([bill(gstin=G2, inv="Z9")], [row()])[1]
    assert (o.status, o.tier) == (L.PENDING, "5")


def test_not_found_after_recheck_is_missing():
    o = one([bill(gstin=G2, inv="Z9")], [row()], not_found=L.MISSING)[1]
    assert o.status == L.MISSING


def test_unreadable_bill_needs_review():
    o = one([bill(total=None)], [row()])[1]
    assert (o.status, o.tier) == (L.NEEDS_REVIEW, "-")


def test_row_claimed_once_and_rejections_respected():
    two = one([bill(1), bill(2)], [row()])
    assert two[1].status == L.MATCHED and two[2].status == L.PENDING
    rej = one([bill(1, inv=None, dt=date(2026, 9, 4))], [row()], rejected={1: {10}})[1]
    assert rej.status == L.PENDING
    assert one([bill(1)], [row()], claimed={10})[1].status == L.PENDING


def test_tolerances_come_from_settings_object():
    wide = L.Tolerances(amount=D("5"))
    assert L.match_all([bill(total="11804")], [row()], wide)[1].status == L.MATCHED
