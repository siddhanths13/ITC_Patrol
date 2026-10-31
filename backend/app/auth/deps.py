import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import hash_token
from app.config import settings
from app.db import get_db, utcnow
from app.models import LoginSession, User

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _load_session(request: Request, db: Session) -> LoginSession | None:
    token = request.cookies.get(settings.session_cookie)
    if not token:
        return None
    sess = db.scalar(select(LoginSession).where(LoginSession.token_hash == hash_token(token)))
    if sess is None:
        return None
    if sess.expires_at < utcnow():  # idle for longer than session_idle_days
        db.delete(sess)
        db.commit()
        return None
    return sess


def current_session(request: Request, db: Session = Depends(get_db)) -> LoginSession:
    sess = _load_session(request, db)
    if sess is None:
        raise HTTPException(401, "Not logged in.")
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("X-CSRF-Token", "")
        if not secrets.compare_digest(sent, sess.csrf_token):
            raise HTTPException(403, "Missing or invalid CSRF token.")
    # Sliding expiry: 7 days idle.
    now = utcnow()
    sess.last_seen = now
    sess.expires_at = now + timedelta(days=settings.session_idle_days)
    db.commit()
    return sess


def current_user(sess: LoginSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, sess.user_id)
    if user is None:
        raise HTTPException(401, "Not logged in.")
    return user
