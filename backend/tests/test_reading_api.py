import io
import json
from pathlib import Path

import pymupdf
import pytest

from app import gstin as gstin_mod
from app.config import settings
from app.reading.deps import get_reader
from app.reading.pipeline import BillReader
from tests.test_reading_pipeline import BILLS, EXP, FakeVision, vision_for

FIX = Path(__file__).parent / "fixtures"
GSTR_SEP = (FIX / "gstr2b_2026-09.json").read_bytes()
SHOP = EXP["shop_gstin"]


@pytest.fixture(autouse=True)
def tmp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))


def use_reader(client, reader):
    client.app.dependency_overrides[get_reader] = lambda: reader


def signup(client, email="a@shop.in", gstin=SHOP):
    r = client.post("/api/auth/signup", json={"email": email, "password": "password1", "gstin": gstin})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def upload(client, h, path: Path, month="2026-09", content_type=None):
    ct = content_type or ("image/jpeg" if path.suffix == ".jpg" else "image/png")
    r = client.post(f"/api/months/{month}/bills", files=[("files", (path.name, path.read_bytes(), ct))], headers=h)
    assert r.status_code == 200, r.text
    return r.json()[0]["bill"]["id"]


def bill_path(prefix):
    return next(BILLS.glob(f"{prefix}_*"))


def put_2b(client, h, month="2026-09"):
    r = client.put(f"/api/months/{month}/gstr2b", files={"file": ("2b.json", GSTR_SEP, "application/json")}, headers=h)
    assert r.status_code == 200, r.text


def results(client):
    r = client.get("/api/months/2026-09/results")
    assert r.status_code == 200, r.text
    return r.json()


def item(res, invoice_id):
    return next(i for i in res["items"] if i["invoice_id"] == invoice_id)


def statuses(client):
    return {b["id"]: b["read_status"] for b in client.get("/api/months/2026-09/bills").json()}


def test_uploaded_bill_is_read_in_the_background_and_matched_with_no_typing(client):
    h = signup(client)
    put_2b(client, h)
    use_reader(client, BillReader(vision_for("bill1")))
    bid = upload(client, h, bill_path("bill1"))
    row = item(results(client), bid)
    assert row["read_status"] == "read" and row["status"] == "matched" and row["tier"] == "1"
    assert row["invoice_no"] == "EO/MH/7700" and row["bill_total"] == "11800.00" and row["doubtful"] == []


def test_bills_uploaded_before_the_gstr2b_are_matched_once_it_arrives(client):
    h = signup(client)
    use_reader(client, BillReader(vision_for("bill2")))
    bid = upload(client, h, bill_path("bill2"))
    assert statuses(client)[bid] == "read"
    put_2b(client, h)
    assert item(results(client), bid)["status"] == "matched"


def test_the_mismatch_sample_is_read_and_flagged_as_mismatch(client):
    h = signup(client)
    put_2b(client, h)
    use_reader(client, BillReader(vision_for("bill4")))
    bid = upload(client, h, bill_path("bill4"))
    row = item(results(client), bid)
    assert row["status"] == "mismatch" and row["tier"] == "1b"


def test_blurry_bill_is_marked_needs_retake_and_nothing_is_written(client):
    h = signup(client)
    put_2b(client, h)
    vision = vision_for("bill2")
    use_reader(client, BillReader(vision))
    bid = upload(client, h, BILLS / "bill7_blurry_ST-1042.jpg")
    assert statuses(client)[bid] == "needs_retake" and vision.calls == 0
    row = item(results(client), bid)
    assert row["invoice_no"] is None and "blurry" in " ".join(row["read_notes"])


def test_doubtful_field_is_a_suggestion_and_the_owner_can_correct_it(client):
    h = signup(client)
    put_2b(client, h)
    use_reader(client, BillReader(vision_for("bill2", invoice_no=("ST-1042", 0.4))))
    bid = upload(client, h, bill_path("bill2"))
    row = item(results(client), bid)
    assert row["invoice_no"] is None and row["doubtful"] == ["invoice_no"] and row["suggestions"] == {"invoice_no": "ST-1042"}
    assert row["status"] == "likely_match" and row["tier"] == "2"  # tier 2: GSTIN + amount + date, number unreadable

    assert client.patch(f"/api/bills/{bid}/fields", json={"invoice_no": "ST-1042"}, headers=h).status_code == 204
    assert item(results(client), bid)["status"] == "matched"


def test_no_vision_configured_falls_back_to_qr_only_and_says_so(client):
    h = signup(client)
    put_2b(client, h)
    use_reader(client, BillReader(vision=None))
    qr_bill = upload(client, h, bill_path("bill1"))
    plain = upload(client, h, bill_path("bill2"))
    res = results(client)
    assert statuses(client) == {qr_bill: "read", plain: "unread"}
    assert item(res, qr_bill)["invoice_no"] == "EO/MH/7700"
    assert any("not configured" in n for n in item(res, qr_bill)["read_notes"])
    assert item(res, plain)["status"] == "needs_review"


def test_pdf_bill_is_read(client):
    h = signup(client)
    put_2b(client, h)
    use_reader(client, BillReader(vision_for("bill6")))
    doc = pymupdf.open()
    doc.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=bill_path("bill6").read_bytes())
    r = client.post("/api/months/2026-09/bills", files=[("files", ("bill6.pdf", doc.tobytes(), "application/pdf"))], headers=h)
    bid = r.json()[0]["bill"]["id"]
    row = item(results(client), bid)
    assert row["invoice_no"] == "EO-MH-7731" and row["status"] == "matched"


def test_one_failing_bill_does_not_stop_the_others(client):
    class Flaky:
        def __init__(self):
            self.n = 0

        def read(self, data, ct):
            self.n += 1
            if self.n == 1:
                raise RuntimeError("boom")
            return BillReader(vision_for("bill2")).read(data, ct)

    h = signup(client)
    use_reader(client, Flaky())
    files = [("files", (p.name, p.read_bytes(), "image/png")) for p in (bill_path("bill2"), bill_path("bill4"))]
    ids = [x["bill"]["id"] for x in client.post("/api/months/2026-09/bills", files=files, headers=h).json()]
    got = statuses(client)
    assert got[ids[0]] == "unread" and got[ids[1]] == "read"


def test_a_bill_corrected_by_hand_is_never_overwritten_by_a_late_read(client):
    from app import db as dbm
    from app.models import Invoice
    from app.reading.service import process_bills

    h = signup(client)
    use_reader(client, BillReader(vision=None))
    bid = upload(client, h, bill_path("bill2"))
    assert client.patch(f"/api/bills/{bid}/fields", json={"invoice_no": "HAND-1", "total": "5900"}, headers=h).status_code == 204
    factory = client.app.dependency_overrides[dbm.get_session_factory]()
    process_bills(factory, BillReader(vision_for("bill2")), [bid])  # a slow read finishing after the edit
    with factory() as db:
        inv = db.get(Invoice, bid)
        assert inv.invoice_no == "HAND-1" and inv.read_status == "read"


def test_bill_addressed_to_another_gstin_is_noted(client):
    other = "29AABFB4321L1Z" + gstin_mod.check_char("29AABFB4321L1Z")
    h = signup(client, "b@shop.in", gstin=other)
    use_reader(client, BillReader(FakeVision(vision_for("bill2").fields, buyer=SHOP)))
    bid = upload(client, h, bill_path("bill2"))
    notes = " ".join(item(_res(client, h, other), bid)["read_notes"])
    assert "addressed to GSTIN" in notes


def _res(client, h, gstin):
    # The lock needs a GSTR-2B for this shop's GSTIN; reuse the fixture re-addressed to it.
    doc = json.loads(GSTR_SEP)
    doc["data"]["gstin"] = gstin
    client.put("/api/months/2026-09/gstr2b", files={"file": ("2b.json", json.dumps(doc).encode(), "application/json")}, headers=h)
    return results(client)


def test_other_owners_cannot_see_reading_results(client):
    h = signup(client)
    use_reader(client, BillReader(vision_for("bill2")))
    bid = upload(client, h, bill_path("bill2"))
    client.cookies.clear()
    signup(client, "c@shop.in", gstin="29AABFB4321L1Z" + gstin_mod.check_char("29AABFB4321L1Z"))
    assert client.get(f"/api/bills/{bid}/file").status_code == 404
    assert client.get("/api/months/2026-09/bills").json() == []
