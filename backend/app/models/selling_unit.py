from sqlalchemy import Boolean, CheckConstraint, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin


class SellingUnit(TimestampMixin, Base):
    __tablename__ = "selling_units"
    __table_args__ = (
        CheckConstraint(
            "code = lower(btrim(code)) AND code ~ '^[a-z][a-z0-9_]*$'", name="code_normalized"
        ),
        CheckConstraint("dimension IN ('count', 'length')", name="dimension_allowed"),
        CheckConstraint("max_quantity_scale BETWEEN 0 AND 6", name="scale_allowed"),
        CheckConstraint("dimension <> 'count' OR max_quantity_scale = 0", name="count_scale_zero"),
        CheckConstraint(
            "label_key = btrim(label_key) AND label_key <> ''", name="label_key_nonempty"
        ),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
    )

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    dimension: Mapped[str] = mapped_column(String(12), nullable=False)
    max_quantity_scale: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    label_key: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
