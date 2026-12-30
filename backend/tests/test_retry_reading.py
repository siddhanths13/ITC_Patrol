import pytest

from app import gstin as gstin_mod
from app.config import settings
from app.db import get_session_factory
from app.models import Invoice
from app.reading.deps import get_reader
from app.reading.pipeline import BillReader
from app.reading.vision import VisionError
from tests.test_reading_api import SHOP, bill_path, signup, statuses, upload, use_reader
from tests.test_reading_pipeline import vision_for


@pytest.fixture(autouse=True)
def tmp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))


class UnavailableVision:
    def extract(self, png):
        raise VisionError("The reading service could not be reached.")


def test_retry_reads_saved_invoice_and_updates_same_record(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    invoice_id = upload(client, headers, bill_path("bill2"))
    assert statuses(client)[invoice_id] == "unread"
    stored_file = client.get(f"/api/bills/{invoice_id}/file").content

    use_reader(client, BillReader(vision_for("bill2")))
    response = client.post(f"/api/invoices/{invoice_id}/retry-reading", headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["success"] is True
    assert statuses(client)[invoice_id] == "read"
    assert client.get(f"/api/bills/{invoice_id}/file").content == stored_file
    assert len(client.get("/api/months/2026-09/bills").json()) == 1
    status = client.get(f"/api/invoices/{invoice_id}/reading-status", headers=headers).json()
    assert status["history"][-1]["status"] == "read"
    assert status["last_attempt_at"]


def test_retry_without_configured_gemini_returns_actionable_message(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    invoice_id = upload(client, headers, bill_path("bill2"))

    response = client.post(f"/api/invoices/{invoice_id}/retry-reading", headers=headers)

    assert response.status_code == 503
    assert response.json()["detail"] == "AI reading is currently unavailable. Please check your API configuration and retry."
    assert statuses(client)[invoice_id] == "unread"
    assert client.get(f"/api/bills/{invoice_id}/file").status_code == 200


def test_retry_handles_remote_vision_failure_without_losing_document(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    invoice_id = upload(client, headers, bill_path("bill2"))
    use_reader(client, BillReader(UnavailableVision()))

    response = client.post(f"/api/invoices/{invoice_id}/retry-reading", headers=headers)

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["message"] == "AI reading is currently unavailable. Please check your API configuration and retry."
    assert statuses(client)[invoice_id] == "unread"
    status = client.get(f"/api/invoices/{invoice_id}/reading-status", headers=headers).json()
    assert status["history"][-1]["status"] == "unavailable"
    assert client.get(f"/api/bills/{invoice_id}/file").status_code == 200


def test_retry_does_not_overwrite_manually_corrected_fields(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    invoice_id = upload(client, headers, bill_path("bill2"))
    correction = {"invoice_no": "HAND-SET-42", "total": "123.45", "buyer_gstin": SHOP}
    assert client.patch(f"/api/bills/{invoice_id}/fields", json=correction, headers=headers).status_code == 204
    use_reader(client, BillReader(vision_for("bill2")))

    response = client.post(f"/api/invoices/{invoice_id}/retry-reading", headers=headers)

    assert response.status_code == 200
    with client.app.dependency_overrides[get_session_factory]()() as db:
        invoice = db.get(Invoice, invoice_id)
        assert invoice.invoice_no == "HAND-SET-42"
        assert str(invoice.total) == "123.45"
        assert invoice.buyer_gstin == SHOP


def test_bulk_retry_processes_only_eligible_invoices_and_reports_counts(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    retry_id = upload(client, headers, bill_path("bill2"))
    read_id = upload(client, headers, bill_path("bill4"))
    use_reader(client, BillReader(vision_for("bill2")))
    assert client.post(f"/api/invoices/{read_id}/retry-reading", headers=headers).json()["success"] is True

    response = client.post("/api/invoices/retry-failed-readings?month=2026-09", headers=headers)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 1 and body["processed"] == 1
    assert body["succeeded"] == 1 and body["failed"] == 0
    assert [entry["invoice_id"] for entry in body["results"]] == [retry_id]
    assert statuses(client)[read_id] == "read"


def test_bulk_retry_reports_each_failed_invoice(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    invoice_ids = [upload(client, headers, bill_path(prefix)) for prefix in ("bill2", "bill4")]
    use_reader(client, BillReader(UnavailableVision()))

    response = client.post("/api/invoices/retry-failed-readings?month=2026-09", headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2 and body["failed"] == 2 and body["succeeded"] == 0
    assert {entry["invoice_id"] for entry in body["results"]} == set(invoice_ids)
    assert all("AI reading is currently unavailable" in entry["message"] for entry in body["results"])


def test_retry_and_status_require_authentication_and_invoice_ownership(client):
    headers = signup(client)
    use_reader(client, BillReader(vision=None))
    invoice_id = upload(client, headers, bill_path("bill2"))
    client.cookies.clear()
    assert client.post(f"/api/invoices/{invoice_id}/retry-reading").status_code == 401
    assert client.get(f"/api/invoices/{invoice_id}/reading-status").status_code == 401
    other_headers = signup(client, "other@shop.in", gstin="29AABFB4321L1Z" + gstin_mod.check_char("29AABFB4321L1Z"))

    assert client.post(f"/api/invoices/{invoice_id}/retry-reading", headers=other_headers).status_code == 404
    assert client.get(f"/api/invoices/{invoice_id}/reading-status", headers=other_headers).status_code == 404
