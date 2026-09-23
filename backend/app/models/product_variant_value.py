from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKeyConstraint, Index, text
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


class ProductVariantValue(Base):
    __tablename__ = "product_variant_values"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_product_variant_values_scope_variant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id", "option_id", "value_id"],
            [
                "product_option_values.store_id",
                "product_option_values.product_id",
                "product_option_values.option_id",
                "product_option_values.id",
            ],
            name="fk_product_variant_values_scope_value",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_product_variant_values_value_variant",
            "store_id",
            "product_id",
            "value_id",
            "variant_id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    variant_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    option_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    value_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
