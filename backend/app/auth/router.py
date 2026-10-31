from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import gstin
from app.auth.deps import current_session, current_user
from app.auth.security import hash_password, hash_token, new_token, verify_password
from app.config import settings
from app.db import get_db, utcnow
from app.models import LoginSession, User

router = APIRouter(prefix="/api/auth", tags=["auth"])

BAD_LOGIN = "Incorrect email or password."


class SignupIn(BaseModel):
    """A1: exactly these three fields and nothing else."""

    model_config = {"extra": "forbid"}
    email: EmailStr
    password: str
    gstin: str


class LoginIn(BaseModel):
    model_config = {"extra": "forbid"}
    email: EmailStr
    password: str


class GstinIn(BaseModel):
    model_config = {"extra": "forbid"}
    gstin: str


class MeOut(BaseModel):
    email: str
    gstin: str
    csrf_token: str


def _start_session(db: Session, user: User, response: Response) -> LoginSession:
    token = new_token()
    now = utcnow()
    sess = LoginSession(
        user_id=user.id,
        token_hash=hash_token(token),
        csrf_token=new_token(),
        last_seen=now,
        expires_at=now + timedelta(days=settings.session_idle_days),
    )
    db.add(sess)
    db.commit()
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=settings.session_idle_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return sess


def _me(user: User, sess: LoginSession) -> MeOut:
    return MeOut(email=user.email, gstin=user.shop_gstin, csrf_token=sess.csrf_token)


@router.post("/signup", response_model=MeOut, status_code=201)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)):
    if len(body.password) < settings.min_password_length:
        raise HTTPException(422, f"Password must be at least {settings.min_password_length} characters.")
    error = gstin.validate(body.gstin)
    if error:
        raise HTTPException(422, error)
    user = User(
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        shop_gstin=gstin.normalize(body.gstin),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "An account with this email already exists.")
    return _me(user, _start_session(db, user, response))


@router.post("/login", response_model=MeOut)
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        raise HTTPException(401, BAD_LOGIN)
    now = utcnow()
    if user.locked_until and user.locked_until > now:
        raise HTTPException(429, f"Too many failed attempts. Try again in {settings.lockout_minutes} minutes.")
    if not verify_password(user.password_hash, body.password):
        user.failed_logins += 1
        if user.failed_logins >= settings.max_failed_logins:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
            user.failed_logins = 0
        db.commit()
        raise HTTPException(401, BAD_LOGIN)
    user.failed_logins = 0
    user.locked_until = None
    db.commit()
    return _me(user, _start_session(db, user, response))


@router.post("/logout", status_code=204)
def logout(response: Response, sess: LoginSession = Depends(current_session), db: Session = Depends(get_db)):
    db.delete(sess)  # ends the session immediately (A4)
    db.commit()
    response.delete_cookie(settings.session_cookie, path="/")


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user), sess: LoginSession = Depends(current_session)):
    return _me(user, sess)


@router.patch("/gstin", response_model=MeOut)
def change_gstin(
    body: GstinIn,
    user: User = Depends(current_user),
    sess: LoginSession = Depends(current_session),
    db: Session = Depends(get_db),
):
    """A5. The UI shows the 'results will be recalculated' warning; matching re-runs once it exists."""
    error = gstin.validate(body.gstin)
    if error:
        raise HTTPException(422, error)
    user.shop_gstin = gstin.normalize(body.gstin)
    db.commit()
    return _me(user, sess)
