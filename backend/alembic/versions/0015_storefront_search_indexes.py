"""Add indexed storefront full-text search vectors.

Revision ID: 0015
Revises: 0014
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple'::regconfig, "
                "coalesce(name, '') || ' ' || coalesce(short_description, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_products_search_vector",
        "products",
        ["search_vector"],
        postgresql_using="gin",
    )
    op.add_column(
        "product_descriptions",
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple'::regconfig, coalesce(plain_text, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_product_descriptions_search_vector",
        "product_descriptions",
        ["search_vector"],
        postgresql_using="gin",
    )
    op.execute(
        sa.text(
            "REVOKE ALL PRIVILEGES ON TABLE products, product_descriptions "
            "FROM PUBLIC, commerce_auth"
        )
    )


def downgrade() -> None:
    op.drop_index(
        "ix_product_descriptions_search_vector",
        table_name="product_descriptions",
        postgresql_using="gin",
    )
    op.drop_column("product_descriptions", "search_vector")
    op.drop_index(
        "ix_products_search_vector",
        table_name="products",
        postgresql_using="gin",
    )
    op.drop_column("products", "search_vector")
