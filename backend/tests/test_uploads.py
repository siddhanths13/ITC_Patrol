import io
import json
from pathlib import Path

import pytest

from app import gstin
from app.config import settings

GOOD = "27AAPFU0939F1ZV"
JPG = b"\xff\xd8\xff\xe0" + b"fakejpegdata" * 10
PNG = b"\x89PNG\r\n\x1a\n" + b"fakepng" * 10
PDF = b"%PDF-1.4\n" + b"x" * 50
FIX = Path(__file__).parent / "fixtures"
GSTR_JSON = (FIX / "gstr2b_2026-09.json").read_bytes()
GSTR_XLSX = (FIX / "gstr2b_2026-09.xlsx").read_bytes()


@pytest.fixture(autouse=True)
def tmp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))
    return tmp_path / "storage"


def signup(client, email="a@shop.in"):
    r = client.post("/api/auth/signup", json={"email": email, "password": "password1", "gstin": GOOD})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def bills(client, h, files, month="2026-09"):
    return client.post(f"/api/months/{month}/bills", files=[("files", f) for f in files], headers=h)


def test_upload_saves_with_random_names_in_monthly_folder(client, tmp_storage):
    h = signup(client)
    r = bills(client, h, [("a.jpg", io.BytesIO(JPG), "image/jpeg"), ("b.png", io.BytesIO(PNG), "image/png"), ("c.pdf", io.BytesIO(PDF), "application/pdf")])
    assert [x["outcome"] for x in r.json()] == ["saved"] * 3
    stored = list((tmp_storage / "1" / "2026-09").iterdir())
    assert len(stored) == 3
    assert not {"a.jpg", "b.png", "c.pdf"} & {p.name for p in stored}


def test_type_is_decided_by_content_not_extension(client):
    h = signup(client)
    r = bills(client, h, [("evil.jpg", io.BytesIO(b"<script>alert(1)</script>"), "image/jpeg")])
    assert r.json()[0]["outcome"] == "rejected"


def test_size_limit(client, monkeypatch):
    h = signup(client)
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    r = bills(client, h, [("big.jpg", io.BytesIO(JPG + b"x" * 200), "image/jpeg")])
    assert r.json()[0]["outcome"] == "rejected" and "MB" in r.json()[0]["message"]


def test_duplicate_flagged_not_saved(client, tmp_storage):
    h = signup(client)
    bills(client, h, [("a.jpg", io.BytesIO(JPG), "image/jpeg")])
    r = bills(client, h, [("copy.jpg", io.BytesIO(JPG), "image/jpeg")])
    assert r.json()[0]["outcome"] == "duplicate"
    assert len(list((tmp_storage / "1" / "2026-09").iterdir())) == 1


def test_bad_month_and_csrf(client):
    h = signup(client)
    assert bills(client, h, [("a.jpg", io.BytesIO(JPG), "image/jpeg")], month="2026-13").status_code == 422
    r = client.post("/api/months/2026-09/bills", files=[("files", ("a.jpg", io.BytesIO(JPG), "image/jpeg"))])
    assert r.status_code == 403


def test_gstr2b_replace_and_lock_status(client, tmp_storage):
    h = signup(client)
    st = client.get("/api/months/2026-09/status").json()
    assert st["unlocked"] is False and st["missing"] == ["bills", "GSTR-2B"]

    bills(client, h, [("a.jpg", io.BytesIO(JPG), "image/jpeg")])
    st = client.get("/api/months/2026-09/status").json()
    assert st["missing"] == ["GSTR-2B"]

    body = GSTR_JSON
    r = client.put("/api/months/2026-09/gstr2b", files={"file": ("2b.json", io.BytesIO(body), "application/json")}, headers=h)
    assert r.status_code == 200 and r.json()["unlocked"] is True
    first = [p for p in (tmp_storage / "1" / "2026-09").iterdir() if p.name.startswith("gstr2b-")]
    client.put("/api/months/2026-09/gstr2b", files={"file": ("2b-v2.json", io.BytesIO(body + b"\n"), "application/json")}, headers=h)
    second = [p for p in (tmp_storage / "1" / "2026-09").iterdir() if p.name.startswith("gstr2b-")]
    assert len(second) == 1 and second != first  # old file replaced


def test_gstr2b_accepts_xlsx_rejects_garbage(client):
    h = signup(client)
    ok = client.put("/api/months/2026-09/gstr2b", files={"file": ("2b.xlsx", io.BytesIO(GSTR_XLSX), "application/octet-stream")}, headers=h)
    assert ok.status_code == 200 and ok.json()["gstr2b"]["kind"] == "xlsx"
    bad = client.put("/api/months/2026-09/gstr2b", files={"file": ("x.xlsx", io.BytesIO(b"not json"), "application/octet-stream")}, headers=h)
    assert bad.status_code == 422


def test_owner_cannot_open_another_owners_bill(client):
    ha = signup(client, "a@shop.in")
    bill_id = bills(client, ha, [("a.jpg", io.BytesIO(JPG), "image/jpeg")]).json()[0]["bill"]["id"]
    assert client.get(f"/api/bills/{bill_id}/file").status_code == 200

    client.cookies.clear()
    hb = signup(client, "b@shop.in")
    assert client.get(f"/api/bills/{bill_id}/file").status_code == 404
    assert client.get("/api/months/2026-09/bills").json() == []
    assert client.get("/api/months/2026-09/status").json()["bills"] == 0


def _rows(client):
    from app import db as dbm
    from app.models import Gstr2bRow

    s = next(client.app.dependency_overrides[dbm.get_db]())
    return s.query(Gstr2bRow).all()


def test_gstr2b_rows_stored_and_replaced_on_reupload(client):
    h = signup(client)
    put = lambda data, name: client.put("/api/months/2026-09/gstr2b", files={"file": (name, io.BytesIO(data), "application/octet-stream")}, headers=h)
    assert put(GSTR_JSON, "a.json").status_code == 200
    assert len(_rows(client)) == 7  # 8 lines, one two-rate invoice summed
    assert put(GSTR_XLSX, "a.xlsx").status_code == 200
    assert len(_rows(client)) == 7  # replaced, not appended


def test_wrong_month_and_wrong_shop_rejected(client):
    h = signup(client)
    put = lambda month: client.put(f"/api/months/{month}/gstr2b", files={"file": ("a.json", io.BytesIO(GSTR_JSON), "application/json")}, headers=h)
    r = put("2026-08")
    assert r.status_code == 422 and "2026-09" in r.json()["detail"]
    assert client.get("/api/months/2026-08/status").json()["gstr2b"] is None  # nothing kept

    client.cookies.clear()
    h2 = client.post("/api/auth/signup", json={"email": "b@shop.in", "password": "password1", "gstin": "29AABFB4321L1Z" + gstin.check_char("29AABFB4321L1Z")})
    h2 = {"X-CSRF-Token": h2.json()["csrf_token"]}
    r = client.put("/api/months/2026-09/gstr2b", files={"file": ("a.json", io.BytesIO(GSTR_JSON), "application/json")}, headers=h2)
    assert r.status_code == 422 and "not your shop" in r.json()["detail"]


def test_unparseable_gstr2b_rejected(client):
    h = signup(client)
    r = client.put("/api/months/2026-09/gstr2b", files={"file": ("a.json", io.BytesIO(b'{"data": {}}'), "application/json")}, headers=h)
    assert r.status_code == 422 and "docdata" in r.json()["detail"]
