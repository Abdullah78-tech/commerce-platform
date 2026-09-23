from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ProductOptionValue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "product_option_values"
    __table_args__ = (
        CheckConstraint(
            "code = lower(btrim(code)) AND code ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'",
            name="code_normalized",
        ),
        CheckConstraint(
            "display_name = btrim(display_name) AND display_name <> ''",
            name="display_name_nonempty",
        ),
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("status IN ('active', 'archived')", name="status_allowed"),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="status_matches_archived_at"
        ),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id", "option_id"],
            ["product_options.store_id", "product_options.product_id", "product_options.id"],
            name="fk_product_option_values_store_product_option",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "store_id", "product_id", "option_id", "id", name="uq_product_option_values_scope_id"
        ),
        UniqueConstraint(
            "store_id",
            "product_id",
            "option_id",
            "code",
            name="uq_product_option_values_scope_code",
        ),
        Index(
            "ix_product_option_values_option_sort",
            "store_id",
            "product_id",
            "option_id",
            "sort_position",
            "id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    option_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
