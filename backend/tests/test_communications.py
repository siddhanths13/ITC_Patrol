import json
import base64
from io import BytesIO
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from urllib.parse import parse_qs, urlparse

import pytest
from openpyxl import Workbook
from fastapi import HTTPException
from sqlalchemy import select
from cryptography.fernet import Fernet

from app import gstin as gstin_mod
from app.communications import gmail
from app.auth.security import hash_token
from app.config import settings
from app.db import get_session_factory, utcnow
from app.models import Communication, CrossPeriodResolution, GmailConnection, GmailOAuthState, Invoice, LoginSession, User
from app.reading.deps import get_reader
from app.reading.pipeline import BillReader
from app.reading.vision import VisionRead
from tests.test_matching_api import GSTR_SEP, _oct_doc, by_inv, put_2b, results, setup_sep
from tests.test_reading_api import bill_path
from tests.test_reading_pipeline import vision_for


@pytest.fixture(autouse=True)
def tmp_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "storage_dir", str(tmp_path / "storage"))


def _supplier(client, headers, gstin="27AAAFS5678K1ZN", name="Sharma Traders", email="accounts@sharma.example"):
    response = client.post("/api/suppliers", json={"gstin": gstin, "name": name, "email": email, "phone": "+91 1234567890", "contact_person": "Accounts"}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _verify(client, headers, supplier):
    record = supplier["emails"][0]
    response = client.post(f"/api/suppliers/{supplier['id']}/emails/{record['id']}/verify", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_manual_supplier_email_is_unverified_and_lookup_is_by_gstin(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    assert supplier["emails"][0]["verified"] is False
    lookup = client.get(f"/api/suppliers/by-gstin/{supplier['gstin']}", headers=headers)
    assert lookup.status_code == 200
    assert lookup.json()["id"] == supplier["id"]
    assert lookup.json()["phone"] == "+91 1234567890"
    verified = _verify(client, headers, supplier)
    assert verified["emails"][0]["verified"] is True


def test_csv_supplier_import_never_verifies_imported_addresses(client):
    headers, _ = setup_sep(client)
    response = client.post(
        "/api/suppliers/import",
        files={"file": ("suppliers.csv", b"gstin,name,email,phone\n27AAAFS5678K1ZN,Sharma Traders,accounts@sharma.example,12345\n", "text/csv")},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 1
    supplier = client.get("/api/suppliers/by-gstin/27AAAFS5678K1ZN", headers=headers).json()
    assert supplier["emails"][0]["verified"] is False
    assert supplier["emails"][0]["source"] == "import"


def test_xlsx_supplier_import_preserves_contacts_as_unverified(client):
    headers, _ = setup_sep(client)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["GSTIN", "Name", "Email", "Phone", "Contact Person"])
    sheet.append(["27AAAFS5678K1ZN", "Sharma Traders", "accounts@sharma.example", "+91 100", "Accounts"])
    buffer = BytesIO()
    workbook.save(buffer)
    response = client.post(
        "/api/suppliers/import",
        files={"file": ("suppliers.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        headers=headers,
    )
    assert response.status_code == 200 and response.json()["imported"] == 1
    supplier = client.get("/api/suppliers/by-gstin/27AAAFS5678K1ZN", headers=headers).json()
    assert supplier["contact_person"] == "Accounts"
    assert supplier["emails"][0]["verified"] is False


def test_invoice_email_extraction_creates_unverified_supplier_contact(client):
    headers, _ = setup_sep(client)
    class Vision:
        def extract(self, image):
            read = vision_for("bill2")
            return VisionRead(read.fields, "27AAPFU0939F1ZV", supplier_email="accounts@sharma.example", supplier_email_confidence=0.98)
    client.app.dependency_overrides[get_reader] = lambda: BillReader(Vision())
    path = bill_path("bill2")
    response = client.post("/api/months/2026-09/bills", files=[("files", (path.name, path.read_bytes(), "image/jpeg"))], headers=headers)
    assert response.status_code == 200
    supplier = client.get("/api/suppliers/by-gstin/27AAAFS5678K1ZN", headers=headers).json()
    assert supplier["emails"][0]["email"] == "accounts@sharma.example"
    assert supplier["emails"][0]["source"] == "invoice"
    assert supplier["emails"][0]["verified"] is False


def test_missing_invoice_draft_contains_stored_fields_and_reporting_period(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers, gstin="27AABCE1234F1Z5", name="Eastern Office Supplies", email="finance@eastern.example")
    _verify(client, headers, supplier)
    drafts = client.get("/api/communications/drafts", headers=headers).json()
    draft = next(item for item in drafts if item["discrepancy_type"] == "missing")
    assert "EO/MH/7790" in draft["subject"]
    assert "GSTR-2B period checked: 2026-09" in draft["body"]
    assert "Total invoice amount: Rs. 3,540.00" in draft["body"]
    assert "correctly reported in GSTR-1/IFF" in draft["body"]
    assert draft["status"] == "AWAITING_APPROVAL"


def test_mismatch_draft_has_values_and_component_differences(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    _verify(client, headers, supplier)
    draft = next(item for item in client.get("/api/communications/drafts", headers=headers).json() if item["discrepancy_type"] == "mismatch")
    assert "purchase invoice Rs. 8,260.00" in draft["body"]
    assert "GSTR-2B Rs. 7,670.00" in draft["body"]
    assert "difference Rs. 590.00" in draft["body"]
    assert "GSTR-2B period: 2026-09" in draft["body"]


def test_multiple_verified_emails_require_owner_selection(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    added = client.patch(
        f"/api/suppliers/{supplier['id']}",
        json={"email": "billing@sharma.example"},
        headers=headers,
    ).json()
    for email_record in added["emails"]:
        verified = client.post(
            f"/api/suppliers/{supplier['id']}/emails/{email_record['id']}/verify",
            headers=headers,
        )
        assert verified.status_code == 200
    invoice = next(item for item in results(client)["items"] if item["status"] == "mismatch")
    ambiguous = client.post("/api/communications/generate", json={"invoice_id": invoice["invoice_id"]}, headers=headers)
    assert ambiguous.status_code == 409
    assert len(ambiguous.json()["detail"]["emails"]) == 2
    selected_email = added["emails"][1]
    selected = client.post(
        "/api/communications/generate",
        json={"invoice_id": invoice["invoice_id"], "supplier_email_id": selected_email["id"]},
        headers=headers,
    )
    assert selected.status_code == 200
    assert selected.json()["supplier_email"] == selected_email["email"]


def test_rematching_does_not_create_duplicate_drafts(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    _verify(client, headers, supplier)
    eastern = _supplier(client, headers, gstin="27AABCE1234F1Z5", name="Eastern Office Supplies", email="finance@eastern.example")
    _verify(client, headers, eastern)
    before = client.get("/api/communications/drafts", headers=headers).json()
    assert len(before) == 2
    rematch = client.post("/api/months/2026-09/match", headers=headers)
    assert rematch.status_code == 200
    after = client.get("/api/communications/drafts", headers=headers).json()
    assert {row["id"] for row in after} == {row["id"] for row in before}


def test_owner_can_edit_email_before_sending(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    _verify(client, headers, supplier)
    draft = client.get("/api/communications/drafts", headers=headers).json()[0]
    response = client.patch(f"/api/communications/{draft['id']}", json={"subject": "Owner-edited subject", "body": "Owner-edited body"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["subject"] == "Owner-edited subject"
    assert response.json()["body"] == "Owner-edited body"


def test_gmail_oauth_state_is_validated_and_credentials_are_encrypted(client, monkeypatch, caplog):
    headers, _ = setup_sep(client)
    monkeypatch.setattr(settings, "gmail_client_id", "client-id")
    monkeypatch.setattr(settings, "gmail_client_secret", "client-secret")
    monkeypatch.setattr(settings, "gmail_redirect_uri", "http://testserver/api/gmail/callback")
    monkeypatch.setattr(settings, "public_base_url", "http://testserver")
    monkeypatch.setattr(settings, "gmail_token_encryption_key", Fernet.generate_key().decode())
    monkeypatch.setattr("app.communications.gmail._post_form", lambda *_args, **_kwargs: {
        "access_token": "secret-access", "refresh_token": "secret-refresh", "expires_in": 3600,
        "id_token": "mock-id-token",
        "scope": "https://www.googleapis.com/auth/gmail.send openid email", "token_type": "Bearer",
    })
    monkeypatch.setattr("app.communications.gmail._verified_google_email", lambda token: "verified@gmail.example")

    start = client.get("/api/gmail/connect?account_label=accounts%40shop.example", headers=headers, follow_redirects=False)
    assert start.status_code == 303
    authorize = urlparse(start.headers["location"])
    params = parse_qs(authorize.query)
    assert set(params["scope"][0].split()) == {"https://www.googleapis.com/auth/gmail.send", "openid", "email"}
    assert params["access_type"] == ["offline"]
    assert params["redirect_uri"] == ["http://testserver/api/gmail/callback"]
    state = params["state"][0]
    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        oauth_state = db.scalar(select(GmailOAuthState))
        session = db.scalar(select(LoginSession))
        assert oauth_state is not None
        assert oauth_state.state_hash != state
        assert oauth_state.session_token_hash == session.token_hash
    callback = client.get(f"/api/gmail/callback?code=mock-code&state={state}", headers=headers, follow_redirects=False)
    assert callback.status_code == 303
    status = client.get("/api/gmail/status", headers=headers).json()
    assert status["connected"] is True and status["account_label"] == "verified@gmail.example"

    with factory() as db:
        connection = db.scalar(select(GmailConnection))
        assert "secret-refresh" not in connection.encrypted_credentials
        assert "secret-access" not in connection.encrypted_credentials
        credentials = gmail._credentials(connection)
        assert credentials["access_token"] == "secret-access"
        assert credentials["refresh_token"] == "secret-refresh"
        assert db.get(GmailOAuthState, oauth_state.id).used_at is not None
    replay = client.get(f"/api/gmail/callback?code=mock-code&state={state}", headers=headers, follow_redirects=False)
    assert replay.status_code == 400
    assert "gmail_oauth_state_reused" in caplog.text


def test_gmail_fernet_round_trip_and_invalid_key(monkeypatch):
    monkeypatch.setattr(settings, "gmail_token_encryption_key", Fernet.generate_key().decode())
    encrypted = gmail._fernet().encrypt(b"test-credentials")
    assert gmail._fernet().decrypt(encrypted) == b"test-credentials"

    monkeypatch.setattr(settings, "gmail_token_encryption_key", "not-a-fernet-key")
    with pytest.raises(HTTPException) as error:
        gmail._fernet()
    assert error.value.status_code == 503
    assert error.value.detail == "Gmail token encryption configuration is invalid."


def _start_oauth(client, headers, monkeypatch):
    monkeypatch.setattr(settings, "gmail_client_id", "client-id")
    monkeypatch.setattr(settings, "gmail_client_secret", "client-secret")
    monkeypatch.setattr(settings, "gmail_redirect_uri", "http://testserver/api/gmail/callback")
    monkeypatch.setattr(settings, "public_base_url", "http://testserver")
    response = client.get("/api/gmail/connect", headers=headers, follow_redirects=False)
    assert response.status_code == 303
    return parse_qs(urlparse(response.headers["location"]).query)["state"][0]


def test_gmail_callback_missing_cookie_keeps_oauth_state_unused(client, monkeypatch, caplog):
    headers, _ = setup_sep(client)
    state = _start_oauth(client, headers, monkeypatch)
    factory = client.app.dependency_overrides[get_session_factory]()
    client.cookies.clear()

    callback = client.get(f"/api/gmail/callback?code=mock-code&state={state}", follow_redirects=False)

    assert callback.status_code == 401
    assert "gmail_oauth_session_cookie_missing" in caplog.text
    with factory() as db:
        oauth_state = db.scalar(select(GmailOAuthState))
        assert oauth_state.used_at is None


def test_gmail_callback_invalid_state_does_not_consume_valid_state(client, monkeypatch, caplog):
    headers, _ = setup_sep(client)
    valid_state = _start_oauth(client, headers, monkeypatch)

    callback = client.get("/api/gmail/callback?code=mock-code&state=not-the-state", headers=headers, follow_redirects=False)

    assert callback.status_code == 400
    assert "gmail_oauth_state_record_not_found" in caplog.text
    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        oauth_state = db.scalar(select(GmailOAuthState))
        assert oauth_state.state_hash == hash_token(valid_state)
        assert oauth_state.used_at is None


def test_gmail_callback_expired_state_is_rejected_without_consumption(client, monkeypatch, caplog):
    headers, _ = setup_sep(client)
    state = _start_oauth(client, headers, monkeypatch)
    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        oauth_state = db.scalar(select(GmailOAuthState))
        oauth_state.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()

    callback = client.get(f"/api/gmail/callback?code=mock-code&state={state}", headers=headers, follow_redirects=False)

    assert callback.status_code == 400
    assert "gmail_oauth_state_expired" in caplog.text
    with factory() as db:
        assert db.scalar(select(GmailOAuthState)).used_at is None


def test_gmail_callback_from_different_login_session_is_rejected(client, monkeypatch, caplog):
    headers, _ = setup_sep(client)
    state = _start_oauth(client, headers, monkeypatch)
    client.cookies.clear()
    other = client.post("/api/auth/signup", json={"email": "other@gmail.com", "password": "password1", "gstin": "29AABFB4321L1Z" + gstin_mod.check_char("29AABFB4321L1Z")})
    assert other.status_code == 201

    callback = client.get(f"/api/gmail/callback?code=mock-code&state={state}", follow_redirects=False)

    assert callback.status_code == 400
    assert "gmail_oauth_session_hash_mismatch" in caplog.text
    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        assert db.scalar(select(GmailOAuthState)).used_at is None


def test_google_openid_email_must_be_verified(client, monkeypatch):
    monkeypatch.setattr(settings, "gmail_client_id", "client-id")
    from google.oauth2 import id_token

    monkeypatch.setattr(id_token, "verify_oauth2_token", lambda *_args, **_kwargs: {
        "email": "not-verified@gmail.example", "email_verified": False,
    })
    from app.communications.gmail import _verified_google_email

    with pytest.raises(HTTPException, match="did not verify"):
        _verified_google_email("mock-id-token")


def test_send_success_is_owner_approved_and_duplicate_protected(client, monkeypatch):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    _verify(client, headers, supplier)
    draft = client.get("/api/communications/drafts", headers=headers).json()[0]
    sent = []
    monkeypatch.setattr("app.communications.gmail.send_message", lambda _db, _user, to, subject, body: sent.append((to, subject, body)) or "gmail-id-123")

    response = client.post(f"/api/communications/{draft['id']}/send", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "SENT"
    assert response.json()["gmail_message_id"] == "gmail-id-123"
    assert response.json()["approved_by"] is not None
    assert response.json()["approved_at"] is not None
    assert len(sent) == 1 and sent[0][0] == "accounts@sharma.example"
    duplicate = client.post(f"/api/communications/{draft['id']}/send", headers=headers)
    assert duplicate.status_code == 409
    assert len(sent) == 1
    history = client.get("/api/communications/history", headers=headers).json()
    assert history[0]["status"] == "SENT" and history[0]["sent_at"]


def test_gmail_api_send_refreshes_expired_token_and_posts_send_only_message(client, monkeypatch):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    _verify(client, headers, supplier)
    draft = next(row for row in client.get("/api/communications/drafts", headers=headers).json() if row["discrepancy_type"] == "mismatch")
    encryption_key = Fernet.generate_key()
    monkeypatch.setattr(settings, "gmail_client_id", "client-id")
    monkeypatch.setattr(settings, "gmail_client_secret", "client-secret")
    monkeypatch.setattr(settings, "gmail_redirect_uri", "http://localhost:3000/api/gmail/callback")
    monkeypatch.setattr(settings, "gmail_token_encryption_key", encryption_key.decode())
    encrypted = Fernet(encryption_key).encrypt(json.dumps({
        "access_token": "expired-token",
        "refresh_token": "refresh-secret",
        "token_type": "Bearer",
        "expires_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
        "scope": "https://www.googleapis.com/auth/gmail.send",
    }).encode()).decode()
    factory = client.app.dependency_overrides[get_session_factory]()
    with factory() as db:
        user = db.scalar(select(User))
        db.add(GmailConnection(user_id=user.id, account_label="accounts@shop.example", encrypted_credentials=encrypted))
        db.commit()

    refreshed = []
    def refresh_token(_url, values):
        refreshed.append(values)
        return {"access_token": "fresh-access-token", "expires_in": 3600}
    monkeypatch.setattr("app.communications.gmail._post_form", refresh_token)

    requests = []
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self): return b'{"id":"gmail-real-path-456"}'
    def fake_urlopen(request, timeout):
        requests.append((request, timeout))
        return FakeResponse()
    monkeypatch.setattr("app.communications.gmail.urlopen", fake_urlopen)

    response = client.post(f"/api/communications/{draft['id']}/send", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["gmail_message_id"] == "gmail-real-path-456"
    assert refreshed[0]["refresh_token"] == "refresh-secret"
    request, timeout = requests[0]
    assert request.full_url == "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
    assert request.get_header("Authorization") == "Bearer fresh-access-token"
    sent = json.loads(request.data)
    message = message_from_bytes(base64.urlsafe_b64decode(sent["raw"] + "=" * (-len(sent["raw"]) % 4)))
    assert message["To"] == "accounts@sharma.example"
    assert message["Subject"] == draft["subject"]
    assert timeout == 30


def test_send_failure_is_recorded_and_resolved_discrepancy_suppresses_followup(client, monkeypatch):
    headers, ids = setup_sep(client)
    supplier = _supplier(client, headers)
    _verify(client, headers, supplier)
    draft = next(item for item in client.get("/api/communications/drafts", headers=headers).json() if item["discrepancy_type"] == "mismatch")
    def failed(*_args, **_kwargs):
        raise HTTPException(502, "mock Gmail failure")
    monkeypatch.setattr("app.communications.gmail.send_message", failed)
    failed_response = client.post(f"/api/communications/{draft['id']}/send", headers=headers)
    assert failed_response.status_code == 502
    history = client.get("/api/communications/history", headers=headers).json()
    assert next(item for item in history if item["id"] == draft["id"])["status"] == "FAILED"

    corrected = {"_ctin": "27AAAFS5678K1ZN", "inum": "ST-1051", "typ": "R", "dt": "12-09-2026", "val": 8260.0, "itcavl": "Y", "rsn": "",
                 "items": [{"num": 1, "rt": 18, "txval": 7000.0, "igst": 1260.0, "cgst": 0.0, "sgst": 0.0, "cess": 0.0}]}
    put_2b(client, headers, _oct_doc([corrected]), month="2026-10")
    generate = client.post("/api/communications/generate", json={"invoice_id": ids["bill4"]}, headers=headers)
    assert generate.status_code == 409
    history = client.get("/api/communications/history", headers=headers).json()
    resolved_history = next(item for item in history if item["id"] == draft["id"])
    assert resolved_history["resolution"] is not None
    assert resolved_history["status"] == "CANCELLED"


def test_connections_and_supplier_routes_require_authentication_and_ownership(client):
    headers, _ = setup_sep(client)
    supplier = _supplier(client, headers)
    client.cookies.clear()
    assert client.get("/api/suppliers").status_code == 401
    other = client.post("/api/auth/signup", json={"email": "other@shop.in", "password": "password1", "gstin": "29AABFB4321L1Z" + __import__("app.gstin", fromlist=["check_char"]).check_char("29AABFB4321L1Z")})
    other_headers = {"X-CSRF-Token": other.json()["csrf_token"]}
    assert client.patch(f"/api/suppliers/{supplier['id']}", json={"name": "intruder"}, headers=other_headers).status_code == 404
    assert client.post("/api/gmail/disconnect", headers=other_headers).status_code == 204
