import io
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app import gstin as gstin_mod
from app.config import settings
from app.db import get_session_factory
from app.models import CrossPeriodResolution, Invoice, Match

FIX = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIX / "expected_2026-09.json").read_text())
GSTR_SEP = (FIX / "gstr2b_2026-09.json").read_bytes()
SHOP = EXPECTED["shop_gstin"]


@pytest.fixture(autouse=True)
def tmp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))


def signup(client, email="a@shop.in", gstin=SHOP):
    r = client.post("/api/auth/signup", json={"email": email, "password": "password1", "gstin": gstin})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def png(n: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + bytes([n]) * 20


def upload_bill(client, h, n, month="2026-09"):
    r = client.post(f"/api/months/{month}/bills", files=[("files", (f"bill{n}.png", io.BytesIO(png(n)), "image/png"))], headers=h)
    return r.json()[0]["bill"]["id"]


def fill(client, h, bill_id, spec, **override):
    body = {k: spec[k] for k in ("supplier_gstin", "supplier_name", "invoice_no", "invoice_date", "taxable", "igst", "cgst", "sgst", "total")}
    body.update(override)
    r = client.patch(f"/api/bills/{bill_id}/fields", json=body, headers=h)
    assert r.status_code == 204, r.text
    return r


def put_2b(client, h, doc: bytes, month="2026-09"):
    r = client.put(f"/api/months/{month}/gstr2b", files={"file": ("2b.json", io.BytesIO(doc), "application/json")}, headers=h)
    assert r.status_code == 200, r.text


def results(client, month="2026-09"):
    r = client.get(f"/api/months/{month}/results")
    assert r.status_code == 200, r.text
    return r.json()


def by_inv(res):
    return {i["invoice_no"]: i for i in res["items"]}


def setup_sep(client):
    h = signup(client)
    ids = {}
    for n, spec in enumerate(EXPECTED["bills"], start=1):
        ids[spec["file"]] = upload_bill(client, h, n)
        fill(client, h, ids[spec["file"]], spec)
    put_2b(client, h, GSTR_SEP)
    return h, ids


def test_sample_month_gives_expected_statuses(client):
    h, ids = setup_sep(client)
    res = results(client)
    items = by_inv(res)
    for spec in EXPECTED["bills"]:
        got = items[spec["invoice_no"]]["status"]
        want = {"pending_or_missing": "pending"}.get(spec["expected"], spec["expected"])
        assert got == want, spec["invoice_no"]
    assert {k: v["count"] for k, v in res["summary"].items() if v["count"]} == {"matched": 4, "mismatch": 1, "pending": 1}
    assert all(items[i]["tier"] == "1" for i in ("EO/MH/7700", "ST-1042", "BP/2209", "EO-MH-7731"))  # dashed number is tier 1
    assert items["ST-1051"]["tier"] == "1b"


def test_mismatch_shows_both_values_and_is_not_claimable(client):
    setup_sep(client)
    mm = by_inv(results(client))["ST-1051"]
    total = next(c for c in mm["compared"] if c["field"] == "invoice total")
    assert (Decimal(total["bill"]), Decimal(total["gstr2b"]), total["same"]) == (Decimal("8260"), Decimal("7670"), False)
    assert mm["claimable"] is False


def test_claimable_itc_counts_only_matched_tax(client):
    setup_sep(client)
    res = results(client)
    # 1800 (7700) + 900 (1042) + 1320 (2209 two rates) + 1800 (dashed 7731)
    assert Decimal(res["claimable_itc"]) == Decimal("5820.00")
    assert Decimal(res["summary"]["matched"]["total"]) == Decimal("11800") + Decimal("5900") + Decimal("11320") + Decimal("11800")


def test_gstr2b_rows_without_bills_listed(client):
    setup_sep(client)
    no_bill = {r["invoice_no"]: r for r in results(client)["in_2b_no_bill"]}
    assert set(no_bill) == set(EXPECTED["unmatched_in_2b"])
    assert no_bill["ST-1060"]["itc_available"] is False


def test_dashboard_locked_until_both_uploaded(client):
    h = signup(client)
    assert client.get("/api/months/2026-09/results").status_code == 409
    upload_bill(client, h, 1)
    assert client.get("/api/months/2026-09/results").status_code == 409  # still no GSTR-2B


def _oct_doc(rows):
    doc = json.loads(GSTR_SEP)
    doc["data"]["rtnprd"] = "102026"
    suppliers = {supplier["ctin"]: supplier for supplier in doc["data"]["docdata"]["b2b"]}
    grouped = {gstin: [] for gstin in suppliers}
    for row in rows:
        value = dict(row)
        supplier_gstin = value.pop("_ctin", doc["data"]["docdata"]["b2b"][0]["ctin"])
        grouped[supplier_gstin].append(value)
    doc["data"]["docdata"]["b2b"] = [
        {**suppliers[gstin], "inv": invoices} for gstin, invoices in grouped.items() if invoices
    ]
    return json.dumps(doc).encode()


def test_pending_becomes_missing_then_closes_when_filed_later(client):
    h, ids = setup_sep(client)
    put_2b(client, h, _oct_doc([]), month="2026-10")  # next month's 2B still lacks EO/MH/7790
    assert by_inv(results(client))["EO/MH/7790"]["status"] == "missing"

    filed = {"inum": "EO/MH/7790", "typ": "R", "dt": "20-09-2026", "val": 3540.0, "itcavl": "Y", "rsn": "",
             "items": [{"num": 1, "rt": 18, "txval": 3000.0, "igst": 0.0, "cgst": 270.0, "sgst": 270.0, "cess": 0.0}]}
    put_2b(client, h, _oct_doc([filed]), month="2026-10")  # supplier files late
    month_results = results(client)
    closed = by_inv(month_results)["EO/MH/7790"]
    assert closed["status"] == "reported_later" and closed["claimable"] is True
    assert closed["resolution"]["source_month"] == "2026-09"
    assert closed["resolution"]["resolution_month"] == "2026-10"


def test_september_mismatch_is_resolved_by_october_with_audit_history(client):
    h, ids = setup_sep(client)
    before = by_inv(results(client))["ST-1051"]
    original_match_id = before["match_id"]
    original_compared = before["compared"]
    correction = {
        "_ctin": "27AAAFS5678K1ZN", "inum": "ST-1051", "typ": "R", "dt": "12-09-2026",
        "val": 8260.0, "itcavl": "Y", "rsn": "",
        "items": [{"num": 1, "rt": 18, "txval": 7000.0, "igst": 1260.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}],
    }
    invoice_count_before = len(client.get("/api/months/2026-09/bills").json())
    put_2b(client, h, _oct_doc([correction]), month="2026-10")

    month_results = results(client)
    resolved = by_inv(month_results)["ST-1051"]
    assert resolved["status"] == "resolved_mismatch"
    assert resolved["claimable"] is True
    assert resolved["match_id"] == original_match_id
    assert resolved["compared"] == original_compared
    assert resolved["resolution"]["original_amount"] == "7670.00"
    assert resolved["resolution"]["invoice_amount"] == "8260.00"
    assert resolved["resolution"]["corrected_amount"] == "8260.00"
    assert resolved["resolution"]["resolution_month"] == "2026-10"
    assert resolved["resolution"]["resolved_at"]
    assert resolved["resolution"]["evidence"]["original"]["status"] == "mismatch"
    assert resolved["resolution"]["evidence"]["correction"]["row_id"]
    assert month_results["summary"]["mismatch"]["count"] == 0
    assert month_results["summary"]["resolved_mismatch"]["count"] == 1
    assert Decimal(month_results["claimable_itc"]) == Decimal("7080.00")
    assert len(client.get("/api/months/2026-09/bills").json()) == invoice_count_before

    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        match = db.get(Match, original_match_id)
        assert match.status == "mismatch"
        assert db.query(CrossPeriodResolution).filter_by(invoice_id=ids["bill4"]).count() == 1


def test_mismatch_stays_unresolved_when_later_amount_is_still_wrong(client):
    h, _ = setup_sep(client)
    incorrect = {
        "_ctin": "27AAAFS5678K1ZN", "inum": "ST-1051", "typ": "R", "dt": "12-09-2026",
        "val": 8200.0, "itcavl": "Y", "rsn": "",
        "items": [{"num": 1, "rt": 18, "txval": 7000.0, "igst": 1200.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}],
    }
    put_2b(client, h, _oct_doc([incorrect]), month="2026-10")

    row = by_inv(results(client))["ST-1051"]
    assert row["status"] == "mismatch"
    assert row["resolution"] is None
    assert next(diff for diff in row["compared"] if diff["field"] == "invoice total")["gstr2b"] == "7670.00"


def test_one_later_record_cannot_resolve_two_historical_invoices(client):
    h, _ = setup_sep(client)
    spec = next(bill for bill in EXPECTED["bills"] if bill["invoice_no"] == "ST-1051")
    duplicate_id = upload_bill(client, h, 99, month="2026-08")
    fill(client, h, duplicate_id, spec)
    correction = {
        "_ctin": "27AAAFS5678K1ZN", "inum": "ST-1051", "typ": "R", "dt": "12-09-2026",
        "val": 8260.0, "itcavl": "Y", "rsn": "",
        "items": [{"num": 1, "rt": 18, "txval": 7000.0, "igst": 1260.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}],
    }
    put_2b(client, h, _oct_doc([correction]), month="2026-10")

    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        invoice_count = db.query(Invoice).filter_by(user_id=1).count()
        resolutions = db.query(CrossPeriodResolution).filter_by(user_id=1).all()
        assert invoice_count == 7
        assert len(resolutions) == 1
        assert resolutions[0].invoice_id != duplicate_id


def test_rerunning_earlier_month_keeps_missing(client):
    h, ids = setup_sep(client)
    put_2b(client, h, _oct_doc([]), month="2026-10")
    put_2b(client, h, GSTR_SEP, month="2026-09")  # re-upload September afterwards
    assert by_inv(results(client))["EO/MH/7790"]["status"] == "missing"


def _s4(client):
    return next(r for r in results(client)["in_2b_no_bill"] if r["invoice_no"] == "MS/0099")["supplier_gstin"]


def _bill7(client, h):
    spec = dict(supplier_gstin=_s4(client), supplier_name="Metro Stationers", invoice_no=None, invoice_date="2026-09-19",
                taxable="1000.00", igst="0.00", cgst="25.00", sgst="25.00", total="1050.00")
    bid = upload_bill(client, h, 7)
    fill(client, h, bid, spec)
    return bid


def test_likely_match_waits_for_confirmation_then_counts(client):
    h, _ = setup_sep(client)
    _bill7(client, h)
    item = next(i for i in results(client)["items"] if i["supplier_name"] == "Metro Stationers")
    assert (item["status"], item["tier"], item["awaiting_confirmation"], item["claimable"]) == ("likely_match", "2", True, False)
    before = Decimal(results(client)["claimable_itc"])

    assert client.post(f"/api/matches/{item['match_id']}/confirm", headers=h).status_code == 204
    after = results(client)
    item = next(i for i in after["items"] if i["supplier_name"] == "Metro Stationers")
    assert item["claimable"] is True and Decimal(after["claimable_itc"]) == before + Decimal("50")
    assert "MS/0099" not in {r["invoice_no"] for r in after["in_2b_no_bill"]}


def test_rejected_candidate_is_not_proposed_again(client):
    h, _ = setup_sep(client)
    _bill7(client, h)
    item = next(i for i in results(client)["items"] if i["supplier_name"] == "Metro Stationers")
    assert client.post(f"/api/matches/{item['match_id']}/reject", headers=h).status_code == 204
    item = next(i for i in results(client)["items"] if i["supplier_name"] == "Metro Stationers")
    assert item["status"] == "pending"
    client.post("/api/months/2026-09/match", headers=h)  # a re-run must not bring it back
    item = next(i for i in results(client)["items"] if i["supplier_name"] == "Metro Stationers")
    assert item["status"] == "pending"
    assert "MS/0099" in {r["invoice_no"] for r in results(client)["in_2b_no_bill"]}


def test_correcting_a_field_rematches(client):
    h, ids = setup_sep(client)
    spec = next(b for b in EXPECTED["bills"] if b["invoice_no"] == "ST-1051")
    fill(client, h, ids["bill4"], spec, taxable="6500.00", igst="1170.00", total="7670.00")  # owner fixes the misread
    assert by_inv(results(client))["ST-1051"]["status"] == "matched"


def test_unreadable_gstin_in_field_is_rejected(client):
    h, ids = setup_sep(client)
    r = client.patch(f"/api/bills/{ids['bill1']}/fields", json={"supplier_gstin": "27AABCE1234F1Z9"}, headers=h)
    assert r.status_code == 422 and "check character" in r.json()["detail"]


def test_unread_bill_needs_review_until_fields_filled(client):
    h = signup(client)
    upload_bill(client, h, 1)
    put_2b(client, h, GSTR_SEP)
    item = results(client)["items"][0]
    assert item["status"] == "needs_review"
    assert "could not be read" in item["explanation"]


def test_other_owner_cannot_touch_matches_or_bills(client):
    h, ids = setup_sep(client)
    _bill7(client, h)
    mid = next(i for i in results(client)["items"] if i["supplier_name"] == "Metro Stationers")["match_id"]
    client.cookies.clear()
    hb = signup(client, "b@shop.in", gstin="29AABFB4321L1Z" + gstin_mod.check_char("29AABFB4321L1Z"))
    assert client.post(f"/api/matches/{mid}/confirm", headers=hb).status_code == 404
    assert client.post(f"/api/matches/{mid}/reject", headers=hb).status_code == 404
    assert client.patch(f"/api/bills/{ids['bill1']}/fields", json={"supplier_name": "x"}, headers=hb).status_code == 404
    assert client.get("/api/months/2026-09/results").status_code == 409  # B has uploaded nothing
