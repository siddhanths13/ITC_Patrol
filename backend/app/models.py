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
    buyer_gstin: Mapped[str | None] = mapped_column(String(15), nullable=True)
    supplier_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    invoice_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invoice_no_clean: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    invoice_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    taxable: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    igst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    cgst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    sgst: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    cess: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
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


class CrossPeriodResolution(Base):
    """Immutable evidence that a later GSTR-2B record resolved an earlier invoice discrepancy."""

    __tablename__ = "cross_period_resolutions"
    __table_args__ = (
        UniqueConstraint("invoice_id"),
        UniqueConstraint("resolution_gstr2b_row_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    original_match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), nullable=True)
    resolution_gstr2b_row_id: Mapped[int | None] = mapped_column(
        ForeignKey("gstr2b_rows.id", ondelete="SET NULL"), nullable=True
    )
    source_month: Mapped[str] = mapped_column(String(7))
    source_status: Mapped[str] = mapped_column(String(20))
    resolution_month: Mapped[str] = mapped_column(String(7))
    resolved_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    evidence: Mapped[str] = mapped_column(Text, default="{}")


class Supplier(Base):
    """Supplier identity is scoped to an owner and keyed by GSTIN."""

    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("user_id", "gstin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    gstin: Mapped[str] = mapped_column(String(15), index=True)
    name: Mapped[str] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    contact_person: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SupplierEmail(Base):
    __tablename__ = "supplier_emails"
    __table_args__ = (UniqueConstraint("supplier_id", "email"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual|invoice|import
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class GmailConnection(Base):
    __tablename__ = "gmail_connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, index=True)
    account_label: Mapped[str | None] = mapped_column(String(320), nullable=True)
    encrypted_credentials: Mapped[str] = mapped_column(Text)
    connected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GmailOAuthState(Base):
    __tablename__ = "gmail_oauth_states"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    session_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    account_label: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Communication(Base):
    __tablename__ = "communications"
    __table_args__ = (UniqueConstraint("idempotency_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True, index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    original_match_id: Mapped[int | None] = mapped_column(ForeignKey("matches.id", ondelete="SET NULL"), nullable=True)
    gstr2b_row_id: Mapped[int | None] = mapped_column(ForeignKey("gstr2b_rows.id", ondelete="SET NULL"), nullable=True)
    supplier_gstin: Mapped[str] = mapped_column(String(15), index=True)
    supplier_email: Mapped[str] = mapped_column(String(320))
    discrepancy_type: Mapped[str] = mapped_column(String(20))  # missing|mismatch
    discrepancy_period: Mapped[str] = mapped_column(String(7))
    idempotency_key: Mapped[str] = mapped_column(String(255), index=True)
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="AWAITING_APPROVAL", index=True)
    gmail_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MatchRejection(Base):
    """A candidate row the owner refused, so it is not proposed again."""

    __tablename__ = "match_rejections"
    __table_args__ = (UniqueConstraint("invoice_id", "gstr2b_row_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    gstr2b_row_id: Mapped[int] = mapped_column(ForeignKey("gstr2b_rows.id", ondelete="CASCADE"))
