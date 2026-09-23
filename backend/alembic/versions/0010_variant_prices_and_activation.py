"""Add variant prices and controlled catalog activation support.

Revision ID: 0010
Revises: 0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_price_lists_store_id_id",
        "price_lists",
        ["store_id", "id"],
    )
    op.create_table(
        "product_variant_prices",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("uuidv7()"),
            nullable=False,
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("product_variant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("price_list_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("amount_minor > 0", name="amount_minor_positive"),
        sa.CheckConstraint("version > 0", name="version_positive"),
        sa.CheckConstraint(
            "updated_at >= created_at",
            name="updated_at_not_before_created_at",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "product_id", "product_variant_id"],
            [
                "product_variants.store_id",
                "product_variants.product_id",
                "product_variants.id",
            ],
            name="fk_product_variant_prices_scope_variant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id", "price_list_id"],
            ["price_lists.store_id", "price_lists.id"],
            name="fk_product_variant_prices_store_price_list",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_product_variant_prices"),
        sa.UniqueConstraint(
            "store_id",
            "product_variant_id",
            "price_list_id",
            name="uq_product_variant_prices_variant_price_list",
        ),
    )
    op.create_index(
        "ix_product_variant_prices_product_variant",
        "product_variant_prices",
        ["store_id", "product_id", "product_variant_id"],
    )
    op.create_index(
        "ix_product_variant_prices_price_list_variant",
        "product_variant_prices",
        ["store_id", "price_list_id", "product_variant_id"],
    )

    op.execute(sa.text("GRANT SELECT, INSERT ON TABLE product_variant_prices TO commerce_runtime"))
    op.execute(
        sa.text(
            "GRANT UPDATE (amount_minor, version, updated_at) "
            "ON TABLE product_variant_prices TO commerce_runtime"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text("REVOKE ALL PRIVILEGES ON TABLE product_variant_prices FROM commerce_runtime")
    )
    op.drop_table("product_variant_prices")
    op.drop_constraint("uq_price_lists_store_id_id", "price_lists", type_="unique")
