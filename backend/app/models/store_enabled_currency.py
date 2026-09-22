from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class StoreEnabledCurrency(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "store_enabled_currencies"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'disabled')", name="status_allowed"),
        CheckConstraint("enabled_at >= created_at", name="enabled_at_not_before_created_at"),
        CheckConstraint(
            "(status = 'active' AND disabled_at IS NULL AND disabled_by_user_id IS NULL) "
            "OR (status = 'disabled' AND disabled_at IS NOT NULL "
            "AND disabled_by_user_id IS NOT NULL)",
            name="status_matches_disabled_fields",
        ),
        CheckConstraint(
            "disabled_at IS NULL OR disabled_at >= enabled_at",
            name="disabled_at_not_before_enabled_at",
        ),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        UniqueConstraint(
            "store_id", "currency_code", name="uq_store_enabled_currencies_store_code"
        ),
        Index("ix_store_enabled_currencies_store_status", "store_id", "status"),
        Index("ix_store_enabled_currencies_currency_code", "currency_code"),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "stores.id", name="fk_store_enabled_currencies_store_id_stores", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    currency_code: Mapped[str] = mapped_column(
        String(3),
        ForeignKey(
            "currencies.code",
            name="fk_store_enabled_currencies_currency_code_currencies",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    enabled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    enabled_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_store_enabled_currencies_enabled_by_user_id_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    disabled_by_user_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_store_enabled_currencies_disabled_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
