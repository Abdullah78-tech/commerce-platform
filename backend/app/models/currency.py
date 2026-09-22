from sqlalchemy import Boolean, CheckConstraint, Index, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin


class Currency(TimestampMixin, Base):
    __tablename__ = "currencies"
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z]{3}$'", name="code_format"),
        CheckConstraint("numeric_code ~ '^[0-9]{3}$'", name="numeric_code_format"),
        CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        CheckConstraint(
            "minor_unit_count IS NULL OR minor_unit_count BETWEEN 0 AND 4",
            name="minor_unit_count_supported",
        ),
        CheckConstraint(
            "classification IN ('currency', 'fund', 'accounting_unit', "
            "'precious_metal', 'testing', 'no_currency', 'other')",
            name="classification_allowed",
        ),
        CheckConstraint(
            "NOT is_storefront_selectable OR "
            "(classification = 'currency' AND minor_unit_count IS NOT NULL)",
            name="storefront_selectable_is_currency",
        ),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        Index(
            "ix_currencies_storefront_code",
            "is_active",
            "is_storefront_selectable",
            "code",
        ),
        Index(
            "ix_currencies_storefront_name",
            "is_active",
            "is_storefront_selectable",
            "name",
        ),
    )

    code: Mapped[str] = mapped_column(String(3), primary_key=True)
    numeric_code: Mapped[str] = mapped_column(String(3), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    minor_unit_count: Mapped[int | None] = mapped_column(SmallInteger)
    classification: Mapped[str] = mapped_column(String(30), nullable=False)
    is_storefront_selectable: Mapped[bool] = mapped_column(Boolean, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
