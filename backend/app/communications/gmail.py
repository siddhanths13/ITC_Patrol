import base64
import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.db import utcnow
from app.models import GmailConnection, GmailOAuthState, User
from app.auth.security import hash_token, new_token

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.send"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
IDENTITY_SCOPES = ("openid", "email")
log = logging.getLogger(__name__)


def _configured() -> None:
    if not all((settings.gmail_client_id, settings.gmail_client_secret, settings.gmail_redirect_uri)):
        raise HTTPException(503, "Gmail OAuth is not configured on the backend.")
    if settings.cookie_secure and (
        not settings.gmail_redirect_uri.startswith("https://")
        or not settings.public_base_url.startswith("https://")
    ):
        raise HTTPException(503, "Gmail OAuth and the public application URL must use HTTPS when secure cookies are enabled.")
    expected_callback = f"{settings.public_base_url.rstrip('/')}/api/gmail/callback"
    if settings.gmail_redirect_uri.rstrip("/") != expected_callback:
        raise HTTPException(503, "Gmail redirect URI must be the same-origin /api/gmail/callback URL on the frontend.")


def _fernet() -> Fernet:
    if not settings.gmail_token_encryption_key:
        raise HTTPException(503, "Gmail token encryption is not configured on the backend.")
    try:
        return Fernet(settings.gmail_token_encryption_key.encode())
    except Exception as error:
        raise HTTPException(503, "Gmail token encryption configuration is invalid.") from error


def status(db: Session, user: User) -> dict:
    connection = db.scalar(select(GmailConnection).where(GmailConnection.user_id == user.id))
    return {
        "connected": connection is not None,
        "account_label": connection.account_label if connection else None,
        "connected_at": connection.connected_at.isoformat() if connection else None,
        "scope": GMAIL_SCOPE if connection else None,
    }


def authorization_url(db: Session, user: User, session_token_hash: str, account_label: str | None = None) -> str:
    _configured()
    state = new_token()
    db.add(GmailOAuthState(
        user_id=user.id,
        state_hash=hash_token(state),
        session_token_hash=session_token_hash,
        account_label=account_label.strip().lower() if account_label and "@" in account_label else None,
        created_at=utcnow(),
        expires_at=utcnow() + timedelta(minutes=10),
    ))
    db.commit()
    params = {
        "client_id": settings.gmail_client_id,
        "redirect_uri": settings.gmail_redirect_uri,
        "response_type": "code",
        "scope": " ".join((GMAIL_SCOPE, *IDENTITY_SCOPES)),
        "access_type": "offline",
        "prompt": "consent select_account",
        "include_granted_scopes": "false",
        "state": state,
    }
    if account_label and "@" in account_label:
        params["login_hint"] = account_label.strip()
    return f"{AUTH_URL}?{urlencode(params)}"


def _post_form(url: str, values: dict[str, str]) -> dict:
    request = Request(url, data=urlencode(values).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, ValueError) as error:
        raise HTTPException(502, "Google OAuth request failed. Check the backend OAuth settings and retry.") from error


def _verified_google_email(token: str) -> str:
    try:
        from google.auth.transport.requests import Request as GoogleAuthRequest
        from google.oauth2 import id_token

        claims = id_token.verify_oauth2_token(token, GoogleAuthRequest(), audience=settings.gmail_client_id)
    except Exception as error:
        log.warning("gmail_oauth_identity_verification_failed")
        raise HTTPException(400, "Google account identity could not be verified. Please reconnect Gmail.") from error
    email = claims.get("email")
    if not isinstance(email, str) or not email or claims.get("email_verified") not in (True, "true"):
        log.warning("gmail_oauth_identity_email_unverified")
        raise HTTPException(400, "Google did not verify an email address for this account.")
    return email.strip().lower()


def complete_callback(db: Session, user: User, session_token_hash: str, code: str, state: str) -> None:
    _configured()
    supplied_state_hash = hash_token(state)
    oauth_state = db.scalar(select(GmailOAuthState).where(GmailOAuthState.state_hash == supplied_state_hash))
    now = utcnow()
    if oauth_state is None:
        log.warning("gmail_oauth_state_record_not_found")
        raise HTTPException(400, "Gmail authorization state is invalid or expired. Please reconnect Gmail.")
    if not secrets.compare_digest(oauth_state.state_hash, supplied_state_hash):
        log.warning("gmail_oauth_state_record_not_found")
        raise HTTPException(400, "Gmail authorization state is invalid or expired. Please reconnect Gmail.")
    stored_session_hash = oauth_state.session_token_hash or ""
    if not secrets.compare_digest(stored_session_hash, session_token_hash):
        log.warning("gmail_oauth_session_hash_mismatch")
        raise HTTPException(400, "Gmail authorization must return in the same logged-in session that started it.")
    if oauth_state.user_id != user.id:
        log.warning("gmail_oauth_session_hash_mismatch")
        raise HTTPException(400, "Gmail authorization must return in the same logged-in session that started it.")
    if oauth_state.expires_at <= now:
        log.warning("gmail_oauth_state_expired")
        raise HTTPException(400, "Gmail authorization state expired. Please reconnect Gmail.")
    if oauth_state.used_at is not None:
        log.warning("gmail_oauth_state_reused")
        raise HTTPException(400, "Gmail authorization state has already been used. Please reconnect Gmail.")

    consumed = db.execute(
        update(GmailOAuthState)
        .where(
            GmailOAuthState.id == oauth_state.id,
            GmailOAuthState.user_id == user.id,
            GmailOAuthState.session_token_hash == session_token_hash,
            GmailOAuthState.expires_at > now,
            GmailOAuthState.used_at.is_(None),
        )
        .values(used_at=now)
    ).rowcount
    if consumed != 1:
        db.rollback()
        log.warning("gmail_oauth_state_reused")
        raise HTTPException(400, "Gmail authorization state has already been used or expired. Please reconnect Gmail.")
    db.commit()
    token_data = _post_form(TOKEN_URL, {
        "code": code,
        "client_id": settings.gmail_client_id,
        "client_secret": settings.gmail_client_secret,
        "redirect_uri": settings.gmail_redirect_uri,
        "grant_type": "authorization_code",
    })
    granted_scopes = set((token_data.get("scope") or "").split())
    if granted_scopes and GMAIL_SCOPE not in granted_scopes:
        raise HTTPException(400, "Google did not grant the required send-only permission.")
    id_token_value = token_data.get("id_token")
    if not id_token_value:
        raise HTTPException(502, "Google did not return a verifiable account identity. Reconnect and approve the requested permissions.")
    verified_email = _verified_google_email(id_token_value)
    credentials = {
        "access_token": token_data.get("access_token"),
        "refresh_token": token_data.get("refresh_token"),
        "token_type": token_data.get("token_type", "Bearer"),
        "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=int(token_data.get("expires_in", 3600)))).isoformat(),
        "scope": " ".join(sorted(granted_scopes or {GMAIL_SCOPE, *IDENTITY_SCOPES})),
    }
    if not credentials["access_token"] or not credentials["refresh_token"]:
        raise HTTPException(502, "Google did not return offline access. Reconnect and approve the permission request.")
    sealed = _fernet().encrypt(json.dumps(credentials).encode()).decode()
    connection = db.scalar(select(GmailConnection).where(GmailConnection.user_id == user.id))
    if connection is None:
        connection = GmailConnection(user_id=user.id, encrypted_credentials=sealed, account_label=verified_email)
        db.add(connection)
    else:
        connection.encrypted_credentials = sealed
        connection.account_label = verified_email
        connection.updated_at = now
    db.commit()


def _credentials(connection: GmailConnection) -> dict:
    try:
        return json.loads(_fernet().decrypt(connection.encrypted_credentials.encode()))
    except (InvalidToken, ValueError, TypeError) as error:
        raise HTTPException(500, "Stored Gmail credentials cannot be decrypted. Reconnect Gmail.") from error


def _save_credentials(db: Session, connection: GmailConnection, credentials: dict) -> None:
    connection.encrypted_credentials = _fernet().encrypt(json.dumps(credentials).encode()).decode()
    connection.updated_at = utcnow()
    db.commit()


def _access_token(db: Session, connection: GmailConnection) -> str:
    credentials = _credentials(connection)
    expires_at = datetime.fromisoformat(credentials["expires_at"])
    if expires_at <= datetime.now(timezone.utc) + timedelta(minutes=1):
        token_data = _post_form(TOKEN_URL, {
            "client_id": settings.gmail_client_id or "",
            "client_secret": settings.gmail_client_secret or "",
            "refresh_token": credentials["refresh_token"],
            "grant_type": "refresh_token",
        })
        credentials["access_token"] = token_data["access_token"]
        credentials["expires_at"] = (datetime.now(timezone.utc) + timedelta(seconds=int(token_data.get("expires_in", 3600)))).isoformat()
        _save_credentials(db, connection, credentials)
    return credentials["access_token"]


def send_message(db: Session, user: User, to: str, subject: str, body: str) -> str:
    _configured()
    connection = db.scalar(select(GmailConnection).where(GmailConnection.user_id == user.id))
    if connection is None:
        raise HTTPException(409, "Connect Gmail before sending supplier emails.")
    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode().rstrip("=")
    request = Request(
        SEND_URL,
        data=json.dumps({"raw": raw}).encode(),
        headers={"Authorization": f"Bearer {_access_token(db, connection)}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, ValueError) as error:
        raise HTTPException(502, "Gmail could not send the message. Check the connection and retry the failed draft.") from error
    message_id = result.get("id")
    if not message_id:
        raise HTTPException(502, "Gmail accepted no message identifier; the send result could not be confirmed.")
    return message_id


def revoke_connection(connection: GmailConnection) -> None:
    """Best-effort revoke; local encrypted credentials are deleted regardless."""
    try:
        credentials = _credentials(connection)
        token = credentials.get("refresh_token") or credentials.get("access_token")
        if token:
            _post_form("https://oauth2.googleapis.com/revoke", {"token": token})
    except HTTPException:
        return
