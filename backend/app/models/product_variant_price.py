from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class ProductVariantPrice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "product_variant_prices"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="amount_minor_positive"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        ForeignKeyConstraint(
            ["store_id", "product_id", "product_variant_id"],
            [
                "product_variants.store_id",
                "product_variants.product_id",
                "product_variants.id",
            ],
            name="fk_product_variant_prices_scope_variant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "price_list_id"],
            ["price_lists.store_id", "price_lists.id"],
            name="fk_product_variant_prices_store_price_list",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "store_id",
            "product_variant_id",
            "price_list_id",
            name="uq_product_variant_prices_variant_price_list",
        ),
        Index(
            "ix_product_variant_prices_product_variant",
            "store_id",
            "product_id",
            "product_variant_id",
        ),
        Index(
            "ix_product_variant_prices_price_list_variant",
            "store_id",
            "price_list_id",
            "product_variant_id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    price_list_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
