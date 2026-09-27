"""Store-owned promotion definitions and immutable scope assignment history."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin


class Promotion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "promotions"
    __table_args__ = (
        CheckConstraint("name = btrim(name) AND name <> ''", name="name_valid"),
        CheckConstraint(
            "promotion_type IN ('percentage', 'fixed_amount', 'buy_x_get_y')",
            name="type_allowed",
        ),
        CheckConstraint(
            "status IN ('draft', 'active', 'suspended', 'archived')",
            name="status_allowed",
        ),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)",
            name="archive_timestamp_matches",
        ),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="schedule_valid"),
        CheckConstraint("priority BETWEEN -10000 AND 10000", name="priority_bounded"),
        CheckConstraint(
            "eligibility_mode IN ('store_wide', 'scoped')", name="eligibility_mode_allowed"
        ),
        CheckConstraint(
            "reward_scope_mode IN ('qualifying', 'explicit')", name="reward_scope_mode_allowed"
        ),
        CheckConstraint(
            "(promotion_type = 'percentage' AND percentage_basis_points BETWEEN 1 AND 10000 "
            "AND fixed_amount_minor IS NULL AND buy_quantity IS NULL AND get_quantity IS NULL) "
            "OR (promotion_type = 'fixed_amount' AND percentage_basis_points IS NULL "
            "AND fixed_amount_minor > 0 AND buy_quantity IS NULL AND get_quantity IS NULL) "
            "OR (promotion_type = 'buy_x_get_y' AND percentage_basis_points IS NULL "
            "AND fixed_amount_minor IS NULL AND buy_quantity > 0 AND get_quantity > 0)",
            name="type_configuration_valid",
        ),
        CheckConstraint(
            "promotion_type = 'buy_x_get_y' OR reward_scope_mode = 'qualifying'",
            name="reward_scope_only_for_buy_x_get_y",
        ),
        CheckConstraint("minimum_qualifying_quantity > 0", name="minimum_quantity_positive"),
        CheckConstraint("minimum_subtotal_minor >= 0", name="minimum_subtotal_nonnegative"),
        CheckConstraint(
            "maximum_discounted_units IS NULL OR maximum_discounted_units > 0",
            name="maximum_units_positive",
        ),
        CheckConstraint(
            "maximum_discount_amount_minor IS NULL OR maximum_discount_amount_minor > 0",
            name="maximum_amount_positive",
        ),
        CheckConstraint(
            "coupon_code IS NULL OR (coupon_code = upper(btrim(coupon_code)) "
            "AND coupon_code ~ '^[A-Z0-9][A-Z0-9_-]{2,63}$')",
            name="coupon_code_normalized",
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_after_created"),
        CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at", name="archived_after_created"
        ),
        UniqueConstraint("store_id", "id", name="uq_promotions_store_id"),
        Index("ix_promotions_store_status_priority", "store_id", "status", "priority", "id"),
        Index("ix_promotions_store_schedule", "store_id", "starts_at", "ends_at", "id"),
        Index(
            "uq_promotions_store_coupon_code",
            "store_id",
            "coupon_code",
            unique=True,
            postgresql_where=text("coupon_code IS NOT NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_promotions_store", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500))
    promotion_type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'draft'"))
    currency_code: Mapped[str] = mapped_column(
        String(3),
        ForeignKey("currencies.code", name="fk_promotions_currency", ondelete="RESTRICT"),
        nullable=False,
    )
    percentage_basis_points: Mapped[int | None] = mapped_column(Integer)
    fixed_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    buy_quantity: Mapped[int | None] = mapped_column(BigInteger)
    get_quantity: Mapped[int | None] = mapped_column(BigInteger)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    stackable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    eligibility_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'store_wide'")
    )
    reward_scope_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'qualifying'")
    )
    coupon_code: Mapped[str | None] = mapped_column(String(64))
    minimum_qualifying_quantity: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("1")
    )
    minimum_subtotal_minor: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    maximum_discounted_units: Mapped[int | None] = mapped_column(BigInteger)
    maximum_discount_amount_minor: Mapped[int | None] = mapped_column(BigInteger)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    created_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_promotions_created_by", ondelete="RESTRICT"),
        nullable=False,
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PromotionScopeAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "promotion_scope_assignments"
    __table_args__ = (
        CheckConstraint("scope_role IN ('qualifying', 'reward')", name="role_allowed"),
        CheckConstraint(
            "scope_type IN ('product', 'variant', 'category', 'collection')",
            name="type_allowed",
        ),
        CheckConstraint(
            "(scope_type = 'product' AND product_id IS NOT NULL AND variant_id IS NULL "
            "AND category_id IS NULL AND collection_id IS NULL) OR "
            "(scope_type = 'variant' AND product_id IS NOT NULL AND variant_id IS NOT NULL "
            "AND category_id IS NULL AND collection_id IS NULL) OR "
            "(scope_type = 'category' AND product_id IS NULL AND variant_id IS NULL "
            "AND category_id IS NOT NULL AND collection_id IS NULL) OR "
            "(scope_type = 'collection' AND product_id IS NULL AND variant_id IS NULL "
            "AND category_id IS NULL AND collection_id IS NOT NULL)",
            name="target_shape_valid",
        ),
        CheckConstraint(
            "(removed_at IS NULL) = (removed_by_user_id IS NULL)", name="removal_fields_match"
        ),
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at", name="removal_after_assignment"
        ),
        ForeignKeyConstraint(
            ["store_id", "promotion_id"],
            ["promotions.store_id", "promotions.id"],
            name="fk_promotion_scopes_store_promotion",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_promotion_scopes_store_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id", "variant_id"],
            ["product_variants.store_id", "product_variants.product_id", "product_variants.id"],
            name="fk_promotion_scopes_store_product_variant",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "category_id"],
            ["categories.store_id", "categories.id"],
            name="fk_promotion_scopes_store_category",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "collection_id"],
            ["collections.store_id", "collections.id"],
            name="fk_promotion_scopes_store_collection",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_promotion_scopes_current_product",
            "store_id",
            "promotion_id",
            "scope_role",
            "product_id",
            unique=True,
            postgresql_where=text("scope_type = 'product' AND removed_at IS NULL"),
        ),
        Index(
            "uq_promotion_scopes_current_variant",
            "store_id",
            "promotion_id",
            "scope_role",
            "variant_id",
            unique=True,
            postgresql_where=text("scope_type = 'variant' AND removed_at IS NULL"),
        ),
        Index(
            "uq_promotion_scopes_current_category",
            "store_id",
            "promotion_id",
            "scope_role",
            "category_id",
            unique=True,
            postgresql_where=text("scope_type = 'category' AND removed_at IS NULL"),
        ),
        Index(
            "uq_promotion_scopes_current_collection",
            "store_id",
            "promotion_id",
            "scope_role",
            "collection_id",
            unique=True,
            postgresql_where=text("scope_type = 'collection' AND removed_at IS NULL"),
        ),
        Index(
            "ix_promotion_scopes_current_promotion",
            "store_id",
            "promotion_id",
            "scope_role",
            "id",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("stores.id", name="fk_promotion_scopes_store", ondelete="RESTRICT"),
        nullable=False,
    )
    promotion_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    scope_role: Mapped[str] = mapped_column(String(16), nullable=False)
    scope_type: Mapped[str] = mapped_column(String(16), nullable=False)
    product_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    variant_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    category_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    collection_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    assigned_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_promotion_scopes_assigned_by", ondelete="RESTRICT"),
        nullable=False,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_by_user_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", name="fk_promotion_scopes_removed_by", ondelete="RESTRICT"),
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
