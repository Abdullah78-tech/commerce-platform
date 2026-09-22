from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class AdminLoginThrottle(Base):
    __tablename__ = "admin_login_throttles"
    __table_args__ = (
        CheckConstraint("identifier_hash ~ '^[0-9a-f]{64}$'", name="identifier_hash_format"),
        CheckConstraint("failure_count >= 0", name="failure_count_nonnegative"),
        CheckConstraint(
            "blocked_until IS NULL OR blocked_until >= window_started_at",
            name="blocked_until_not_before_window",
        ),
        CheckConstraint("updated_at >= window_started_at", name="updated_at_not_before_window"),
    )

    identifier_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    failure_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
