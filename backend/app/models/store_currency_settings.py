from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class StoreCurrencySettings(Base):
    __tablename__ = "store_currency_settings"
    __table_args__ = (
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        Index("ix_store_currency_settings_default_currency_code", "default_currency_code"),
        Index("ix_store_currency_settings_configured_by_user_id", "configured_by_user_id"),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "stores.id", name="fk_store_currency_settings_store_id_stores", ondelete="RESTRICT"
        ),
        primary_key=True,
    )
    default_currency_code: Mapped[str] = mapped_column(
        String(3),
        ForeignKey(
            "currencies.code",
            name="fk_store_currency_settings_default_currency_code_currencies",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    configured_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_store_currency_settings_configured_by_user_id_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
