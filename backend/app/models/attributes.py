from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

ATTRIBUTE_TYPES = (
    "short_text",
    "long_text",
    "integer",
    "decimal",
    "boolean",
    "date",
    "single_choice",
    "multiple_choice",
)


class AttributeDefinition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "attribute_definitions"
    __table_args__ = (
        CheckConstraint(
            "code = lower(btrim(code)) AND code ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'",
            name="code_normalized",
        ),
        CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        CheckConstraint(
            "data_type IN "
            "('short_text','long_text','integer','decimal','boolean','date','single_choic"
            "e','multiple_choice')",
            name="data_type_allowed",
        ),
        CheckConstraint(
            "unit_code IS NULL OR (data_type IN ('integer','decimal') AND unit_code ~ "
            "'^[a-z0-9]+(?:-[a-z0-9]+)*$')",
            name="unit_compatible",
        ),
        CheckConstraint("status IN ('active','archived')", name="status_allowed"),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="status_matches_archived_at"
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_attribute_definitions_store_id_stores",
            ondelete="RESTRICT",
        ),
        UniqueConstraint("store_id", "id", name="uq_attribute_definitions_store_id_id"),
        UniqueConstraint(
            "store_id", "id", "data_type", name="uq_attribute_definitions_store_id_id_type"
        ),
        UniqueConstraint("store_id", "code", name="uq_attribute_definitions_store_code"),
        Index("ix_attribute_definitions_store_status_name", "store_id", "status", "name", "id"),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    help_text: Mapped[str | None] = mapped_column(String(1000))
    data_type: Mapped[str] = mapped_column(String(20), nullable=False)
    unit_code: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    created_by_user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey(
            "users.id",
            name="fk_attribute_definitions_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AttributeChoice(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "attribute_choices"
    __table_args__ = (
        CheckConstraint(
            "code = lower(btrim(code)) AND code ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$'",
            name="code_normalized",
        ),
        CheckConstraint("label = btrim(label) AND label <> ''", name="label_nonempty"),
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint("status IN ('active','archived')", name="status_allowed"),
        CheckConstraint(
            "(status = 'archived') = (archived_at IS NOT NULL)", name="status_matches_archived_at"
        ),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        CheckConstraint(
            "choice_type IN ('single_choice','multiple_choice')", name="choice_type_allowed"
        ),
        ForeignKeyConstraint(
            ["store_id", "attribute_definition_id", "choice_type"],
            [
                "attribute_definitions.store_id",
                "attribute_definitions.id",
                "attribute_definitions.data_type",
            ],
            name="fk_attribute_choices_store_definition_type",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "store_id", "attribute_definition_id", "id", name="uq_attribute_choices_scope_id"
        ),
        UniqueConstraint(
            "store_id", "attribute_definition_id", "code", name="uq_attribute_choices_scope_code"
        ),
        Index(
            "ix_attribute_choices_definition_sort",
            "store_id",
            "attribute_definition_id",
            "sort_position",
            "id",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    attribute_definition_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True), nullable=False
    )
    choice_type: Mapped[str] = mapped_column(String(20), nullable=False)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("1"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CategoryAttributeAssignment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "category_attribute_assignments"
    __table_args__ = (
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint(
            "display_group = btrim(display_group) AND display_group <> ''",
            name="display_group_nonempty",
        ),
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at", name="removal_after_assignment"
        ),
        ForeignKeyConstraint(
            ["store_id", "category_id"],
            ["categories.store_id", "categories.id"],
            name="fk_category_attribute_assignments_store_category",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "attribute_definition_id"],
            ["attribute_definitions.store_id", "attribute_definitions.id"],
            name="fk_category_attribute_assignments_store_definition",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_category_attribute_assignments_current",
            "store_id",
            "category_id",
            "attribute_definition_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_category_attribute_assignments_order",
            "store_id",
            "category_id",
            "sort_position",
            "attribute_definition_id",
            postgresql_where=text("removed_at IS NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    category_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    attribute_definition_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True), nullable=False
    )
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    filterable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    searchable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    comparable: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    display_group: Mapped[str] = mapped_column(
        String(80), nullable=False, server_default=text("'General'")
    )
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductAttributeValue(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "product_attribute_values"
    __table_args__ = (
        CheckConstraint(
            "value_type IN "
            "('short_text','long_text','integer','decimal','boolean','date','single_choic"
            "e','multiple_choice')",
            name="value_type_allowed",
        ),
        CheckConstraint("sort_position >= 0", name="sort_position_nonnegative"),
        CheckConstraint(
            "removed_at IS NULL OR removed_at >= assigned_at", name="removal_after_assignment"
        ),
        CheckConstraint(
            "short_text_value IS NULL OR short_text_value <> ''", name="short_text_nonempty"
        ),
        CheckConstraint(
            "long_text_value IS NULL OR long_text_value <> ''", name="long_text_nonempty"
        ),
        CheckConstraint(
            "(value_type = 'short_text' AND short_text_value IS NOT NULL AND "
            "long_text_value IS NULL AND integer_value IS NULL AND decimal_value IS "
            "NULL AND boolean_value IS NULL AND date_value IS NULL AND choice_id IS "
            "NULL) OR (value_type = 'long_text' AND long_text_value IS NOT NULL AND "
            "short_text_value IS NULL AND integer_value IS NULL AND decimal_value IS "
            "NULL AND boolean_value IS NULL AND date_value IS NULL AND choice_id IS "
            "NULL) OR (value_type = 'integer' AND integer_value IS NOT NULL AND "
            "short_text_value IS NULL AND long_text_value IS NULL AND decimal_value IS "
            "NULL AND boolean_value IS NULL AND date_value IS NULL AND choice_id IS "
            "NULL) OR (value_type = 'decimal' AND decimal_value IS NOT NULL AND "
            "short_text_value IS NULL AND long_text_value IS NULL AND integer_value IS "
            "NULL AND boolean_value IS NULL AND date_value IS NULL AND choice_id IS "
            "NULL) OR (value_type = 'boolean' AND boolean_value IS NOT NULL AND "
            "short_text_value IS NULL AND long_text_value IS NULL AND integer_value IS "
            "NULL AND decimal_value IS NULL AND date_value IS NULL AND choice_id IS "
            "NULL) OR (value_type = 'date' AND date_value IS NOT NULL AND "
            "short_text_value IS NULL AND long_text_value IS NULL AND integer_value IS "
            "NULL AND decimal_value IS NULL AND boolean_value IS NULL AND choice_id IS "
            "NULL) OR (value_type IN ('single_choice','multiple_choice') AND choice_id "
            "IS NOT NULL AND short_text_value IS NULL AND long_text_value IS NULL AND "
            "integer_value IS NULL AND decimal_value IS NULL AND boolean_value IS NULL "
            "AND date_value IS NULL)",
            name="typed_value_matches",
        ),
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_attribute_values_store_product",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "attribute_definition_id", "value_type"],
            [
                "attribute_definitions.store_id",
                "attribute_definitions.id",
                "attribute_definitions.data_type",
            ],
            name="fk_product_attribute_values_store_definition_type",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["store_id", "attribute_definition_id", "choice_id"],
            [
                "attribute_choices.store_id",
                "attribute_choices.attribute_definition_id",
                "attribute_choices.id",
            ],
            name="fk_product_attribute_values_store_definition_choice",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_product_attribute_values_current_scalar",
            "store_id",
            "product_id",
            "attribute_definition_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL AND value_type <> 'multiple_choice'"),
        ),
        Index(
            "uq_product_attribute_values_current_choice",
            "store_id",
            "product_id",
            "attribute_definition_id",
            "choice_id",
            unique=True,
            postgresql_where=text("removed_at IS NULL AND value_type = 'multiple_choice'"),
        ),
        Index(
            "ix_product_attribute_values_product",
            "store_id",
            "product_id",
            "attribute_definition_id",
            "sort_position",
            postgresql_where=text("removed_at IS NULL"),
        ),
        Index(
            "ix_product_attribute_values_choice",
            "store_id",
            "attribute_definition_id",
            "choice_id",
            "product_id",
            postgresql_where=text("removed_at IS NULL AND choice_id IS NOT NULL"),
        ),
        Index(
            "ix_product_attribute_values_decimal",
            "store_id",
            "attribute_definition_id",
            "decimal_value",
            "product_id",
            postgresql_where=text("removed_at IS NULL AND decimal_value IS NOT NULL"),
        ),
        Index(
            "ix_product_attribute_values_integer",
            "store_id",
            "attribute_definition_id",
            "integer_value",
            "product_id",
            postgresql_where=text("removed_at IS NULL AND integer_value IS NOT NULL"),
        ),
        Index(
            "ix_product_attribute_values_date",
            "store_id",
            "attribute_definition_id",
            "date_value",
            "product_id",
            postgresql_where=text("removed_at IS NULL AND date_value IS NOT NULL"),
        ),
        Index(
            "ix_product_attribute_values_boolean",
            "store_id",
            "attribute_definition_id",
            "boolean_value",
            "product_id",
            postgresql_where=text("removed_at IS NULL AND boolean_value IS NOT NULL"),
        ),
        Index(
            "ix_product_attribute_values_short_text",
            "store_id",
            "attribute_definition_id",
            "short_text_value",
            "product_id",
            postgresql_where=text("removed_at IS NULL AND short_text_value IS NOT NULL"),
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), nullable=False)
    attribute_definition_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True), nullable=False
    )
    value_type: Mapped[str] = mapped_column(String(20), nullable=False)
    short_text_value: Mapped[str | None] = mapped_column(String(500))
    long_text_value: Mapped[str | None] = mapped_column(String(10000))
    integer_value: Mapped[int | None] = mapped_column(BigInteger)
    decimal_value: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    boolean_value: Mapped[bool | None] = mapped_column(Boolean)
    date_value: Mapped[date | None] = mapped_column(Date)
    choice_id: Mapped[UUID | None] = mapped_column(PostgreSQLUUID(as_uuid=True))
    sort_position: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductDescription(Base):
    __tablename__ = "product_descriptions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["store_id", "product_id"],
            ["products.store_id", "products.id"],
            name="fk_product_descriptions_store_product",
            ondelete="RESTRICT",
        ),
        CheckConstraint("schema_version = 1", name="schema_version_supported"),
        CheckConstraint("octet_length(document::text) <= 65536", name="document_size_bounded"),
        CheckConstraint("length(plain_text) <= 50000", name="plain_text_bounded"),
        CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        Index(
            "ix_product_descriptions_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
    )

    store_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    product_id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True)
    document: Mapped[dict] = mapped_column(JSONB, nullable=False)
    schema_version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("1")
    )
    plain_text: Mapped[str] = mapped_column(Text, nullable=False)
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple'::regconfig, coalesce(plain_text, ''))",
            persisted=True,
        ),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP")
    )
