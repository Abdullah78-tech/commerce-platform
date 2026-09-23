from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import UUIDPrimaryKeyMixin


class ProductCollectionAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "product_collection_assignments"
    __table_args__ = (
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint(
            "(removed_at IS NULL) = (removed_by_user_id IS NULL)",
            name="removal_fields_match",
        ),
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at",
            name="removed_at_not_before_assigned_at",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_collection_assignments_store_product_products",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "collection_id"],
            ["collections.store_id", "collections.id"],
            name="fk_product_collection_assignments_store_collection_collections",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_product_collection_assignments_current",
            "store_id",
            "product_id",
            "collection_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_product_collection_assignments_product_sort",
            "store_id",
            "product_id",
            "sort_position",
            "collection_id",
            "id",
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_product_collection_assignments_collection_sort",
            "store_id",
            "collection_id",
            "sort_position",
            "product_id",
            "id",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "stores.id",
            name="fk_product_collection_assignments_store_id_stores",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    collection_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    assigned_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_product_collection_assignments_assigned_by_user_id_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_by_user_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_product_collection_assignments_removed_by_user_id_users",
            ondelete="RESTRICT",
        ),
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
