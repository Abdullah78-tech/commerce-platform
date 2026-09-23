from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class AdminLoginRateLimit(Base):
    __tablename__ = "admin_login_rate_limits"
    __table_args__ = (
        CheckConstraint("scope IN ('client_5m', 'client_1h', 'global_1m')", name="scope_allowed"),
        CheckConstraint("key_hash ~ '^[0-9a-f]{64}$'", name="key_hash_format"),
        CheckConstraint("attempt_count > 0", name="attempt_count_positive"),
        CheckConstraint("expires_at > window_started_at", name="expiry_after_start"),
        Index("ix_admin_login_rate_limits_expires_at", "expires_at"),
    )

    scope: Mapped[str] = mapped_column(String(16), primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
