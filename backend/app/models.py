from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utcnow


class User(Base):
    """One account is one shop, so the shop GSTIN lives here."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    shop_gstin: Mapped[str] = mapped_column(String(15))
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Invoice(Base):
    """One row per uploaded bill. Extracted fields are filled by the reading step (milestone 4)."""

    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)  # YYYY-MM
    file_path: Mapped[str] = mapped_column(String(500))
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    file_hash: Mapped[str] = mapped_column(String(64), index=True)
    read_status: Mapped[str] = mapped_column(String(20), default="uploaded")  # uploaded|reading|read|needs_retake
    # Extracted or owner-corrected fields (null = unreadable / not entered yet).
    supplier_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    invoice_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invoice_no_clean: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    taxable: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    igst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    cgst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    sgst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    field_confidence: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON, filled by bill reading
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Gstr2bUpload(Base):
    """The month's GSTR-2B file. One per user per month; a new upload replaces the old one."""

    __tablename__ = "gstr2b_uploads"
    __table_args__ = (UniqueConstraint("user_id", "month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7))
    file_path: Mapped[str] = mapped_column(String(500))
    original_name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(10))  # xlsx|json
    file_hash: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Gstr2bRow(Base):
    """One row per invoice line in the month's GSTR-2B (multi-rate lines already summed)."""

    __tablename__ = "gstr2b_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    supplier_gstin: Mapped[str] = mapped_column(String(15), index=True)
    supplier_name: Mapped[str] = mapped_column(String(255))
    invoice_no: Mapped[str] = mapped_column(String(64))
    invoice_no_clean: Mapped[str] = mapped_column(String(64), index=True)
    invoice_date: Mapped[date] = mapped_column(Date)
    invoice_value: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    taxable: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    igst: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    cgst: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    sgst: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    cess: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    itc_available: Mapped[bool] = mapped_column(Boolean)
    reason: Mapped[str] = mapped_column(String(255), default="")
    irn: Mapped[str] = mapped_column(String(64), default="")


class Match(Base):
    """Result of comparing one bill with the GSTR-2B. One row per bill; recomputed on every upload."""

    __tablename__ = "matches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), unique=True)
    gstr2b_row_id: Mapped[int | None] = mapped_column(ForeignKey("gstr2b_rows.id", ondelete="SET NULL"), nullable=True)
    tier: Mapped[str] = mapped_column(String(3))  # 1, 1b, 2, 3, 4, 5 or - (never compared)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(20), index=True)
    owner_confirmed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="{}")  # JSON: explanation, compared values, candidates
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MatchRejection(Base):
    """A candidate row the owner refused, so it is not proposed again."""

    __tablename__ = "match_rejections"
    __table_args__ = (UniqueConstraint("invoice_id", "gstr2b_row_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    gstr2b_row_id: Mapped[int] = mapped_column(ForeignKey("gstr2b_rows.id", ondelete="CASCADE"))
