"""Create the store currency foundation and seed ISO 4217 reference data.

Revision ID: 0005
Revises: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CURRENCY_DATA_VERSION = "2026-09-17"
CURRENCIES = (
    ("AED", "784", "UAE Dirham", 2),
    ("AFN", "971", "Afghani", 2),
    ("ALL", "008", "Lek", 2),
    ("AMD", "051", "Armenian Dram", 2),
    ("AOA", "973", "Kwanza", 2),
    ("ARS", "032", "Argentine Peso", 2),
    ("AUD", "036", "Australian Dollar", 2),
    ("AWG", "533", "Aruban Florin", 2),
    ("AZN", "944", "Azerbaijan Manat", 2),
    ("BAM", "977", "Convertible Mark", 2),
    ("BBD", "052", "Barbados Dollar", 2),
    ("BDT", "050", "Taka", 2),
    ("BHD", "048", "Bahraini Dinar", 3),
    ("BIF", "108", "Burundi Franc", 0),
    ("BMD", "060", "Bermudian Dollar", 2),
    ("BND", "096", "Brunei Dollar", 2),
    ("BOB", "068", "Boliviano", 2),
    ("BOV", "984", "Mvdol", 2),
    ("BRL", "986", "Brazilian Real", 2),
    ("BSD", "044", "Bahamian Dollar", 2),
    ("BTN", "064", "Ngultrum", 2),
    ("BWP", "072", "Pula", 2),
    ("BYN", "933", "Belarusian Ruble", 2),
    ("BZD", "084", "Belize Dollar", 2),
    ("CAD", "124", "Canadian Dollar", 2),
    ("CDF", "976", "Congolese Franc", 2),
    ("CHE", "947", "WIR Euro", 2),
    ("CHF", "756", "Swiss Franc", 2),
    ("CHW", "948", "WIR Franc", 2),
    ("CLF", "990", "Unidad de Fomento", 4),
    ("CLP", "152", "Chilean Peso", 0),
    ("CNY", "156", "Yuan Renminbi", 2),
    ("COP", "170", "Colombian Peso", 2),
    ("COU", "970", "Unidad de Valor Real", 2),
    ("CRC", "188", "Costa Rican Colon", 2),
    ("CUP", "192", "Cuban Peso", 2),
    ("CVE", "132", "Cabo Verde Escudo", 2),
    ("CZK", "203", "Czech Koruna", 2),
    ("DJF", "262", "Djibouti Franc", 0),
    ("DKK", "208", "Danish Krone", 2),
    ("DOP", "214", "Dominican Peso", 2),
    ("DZD", "012", "Algerian Dinar", 2),
    ("EGP", "818", "Egyptian Pound", 2),
    ("ERN", "232", "Nakfa", 2),
    ("ETB", "230", "Ethiopian Birr", 2),
    ("EUR", "978", "Euro", 2),
    ("FJD", "242", "Fiji Dollar", 2),
    ("FKP", "238", "Falkland Islands Pound", 2),
    ("GBP", "826", "Pound Sterling", 2),
    ("GEL", "981", "Lari", 2),
    ("GHS", "936", "Ghana Cedi", 2),
    ("GIP", "292", "Gibraltar Pound", 2),
    ("GMD", "270", "Dalasi", 2),
    ("GNF", "324", "Guinean Franc", 0),
    ("GTQ", "320", "Quetzal", 2),
    ("GYD", "328", "Guyana Dollar", 2),
    ("HKD", "344", "Hong Kong Dollar", 2),
    ("HNL", "340", "Lempira", 2),
    ("HTG", "332", "Gourde", 2),
    ("HUF", "348", "Forint", 2),
    ("IDR", "360", "Rupiah", 2),
    ("ILS", "376", "New Israeli Sheqel", 2),
    ("INR", "356", "Indian Rupee", 2),
    ("IQD", "368", "Iraqi Dinar", 3),
    ("IRR", "364", "Iranian Rial", 2),
    ("ISK", "352", "Iceland Krona", 0),
    ("JMD", "388", "Jamaican Dollar", 2),
    ("JOD", "400", "Jordanian Dinar", 3),
    ("JPY", "392", "Yen", 0),
    ("KES", "404", "Kenyan Shilling", 2),
    ("KGS", "417", "Som", 2),
    ("KHR", "116", "Riel", 2),
    ("KMF", "174", "Comorian Franc", 0),
    ("KPW", "408", "North Korean Won", 2),
    ("KRW", "410", "Won", 0),
    ("KWD", "414", "Kuwaiti Dinar", 3),
    ("KYD", "136", "Cayman Islands Dollar", 2),
    ("KZT", "398", "Tenge", 2),
    ("LAK", "418", "Lao Kip", 2),
    ("LBP", "422", "Lebanese Pound", 2),
    ("LKR", "144", "Sri Lanka Rupee", 2),
    ("LRD", "430", "Liberian Dollar", 2),
    ("LSL", "426", "Loti", 2),
    ("LYD", "434", "Libyan Dinar", 3),
    ("MAD", "504", "Moroccan Dirham", 2),
    ("MDL", "498", "Moldovan Leu", 2),
    ("MGA", "969", "Malagasy Ariary", 2),
    ("MKD", "807", "Denar", 2),
    ("MMK", "104", "Kyat", 2),
    ("MNT", "496", "Tugrik", 2),
    ("MOP", "446", "Pataca", 2),
    ("MRU", "929", "Ouguiya", 2),
    ("MUR", "480", "Mauritius Rupee", 2),
    ("MVR", "462", "Rufiyaa", 2),
    ("MWK", "454", "Malawi Kwacha", 2),
    ("MXN", "484", "Mexican Peso", 2),
    ("MXV", "979", "Mexican Unidad de Inversion (UDI)", 2),
    ("MYR", "458", "Malaysian Ringgit", 2),
    ("MZN", "943", "Mozambique Metical", 2),
    ("NAD", "516", "Namibia Dollar", 2),
    ("NGN", "566", "Naira", 2),
    ("NIO", "558", "Cordoba Oro", 2),
    ("NOK", "578", "Norwegian Krone", 2),
    ("NPR", "524", "Nepalese Rupee", 2),
    ("NZD", "554", "New Zealand Dollar", 2),
    ("OMR", "512", "Rial Omani", 3),
    ("PAB", "590", "Balboa", 2),
    ("PEN", "604", "Sol", 2),
    ("PGK", "598", "Kina", 2),
    ("PHP", "608", "Philippine Peso", 2),
    ("PKR", "586", "Pakistan Rupee", 2),
    ("PLN", "985", "Zloty", 2),
    ("PYG", "600", "Guarani", 0),
    ("QAR", "634", "Qatari Rial", 2),
    ("RON", "946", "Romanian Leu", 2),
    ("RSD", "941", "Serbian Dinar", 2),
    ("RUB", "643", "Russian Ruble", 2),
    ("RWF", "646", "Rwanda Franc", 0),
    ("SAR", "682", "Saudi Riyal", 2),
    ("SBD", "090", "Solomon Islands Dollar", 2),
    ("SCR", "690", "Seychelles Rupee", 2),
    ("SDG", "938", "Sudanese Pound", 2),
    ("SEK", "752", "Swedish Krona", 2),
    ("SGD", "702", "Singapore Dollar", 2),
    ("SHP", "654", "Saint Helena Pound", 2),
    ("SLE", "925", "Leone", 2),
    ("SOS", "706", "Somali Shilling", 2),
    ("SRD", "968", "Surinam Dollar", 2),
    ("SSP", "728", "South Sudanese Pound", 2),
    ("STN", "930", "Dobra", 2),
    ("SVC", "222", "El Salvador Colon", 2),
    ("SYP", "760", "Syrian Pound", 2),
    ("SZL", "748", "Lilangeni", 2),
    ("THB", "764", "Baht", 2),
    ("TJS", "972", "Somoni", 2),
    ("TMT", "934", "Turkmenistan New Manat", 2),
    ("TND", "788", "Tunisian Dinar", 3),
    ("TOP", "776", "Pa’anga", 2),
    ("TRY", "949", "Turkish Lira", 2),
    ("TTD", "780", "Trinidad and Tobago Dollar", 2),
    ("TWD", "901", "New Taiwan Dollar", 2),
    ("TZS", "834", "Tanzanian Shilling", 2),
    ("UAH", "980", "Hryvnia", 2),
    ("UGX", "800", "Uganda Shilling", 0),
    ("USD", "840", "US Dollar", 2),
    ("USN", "997", "US Dollar (Next day)", 2),
    ("UYI", "940", "Uruguay Peso en Unidades Indexadas (UI)", 0),
    ("UYU", "858", "Peso Uruguayo", 2),
    ("UYW", "927", "Unidad Previsional", 4),
    ("UZS", "860", "Uzbekistan Sum", 2),
    ("VED", "926", "Bolívar Soberano", 2),
    ("VES", "928", "Bolívar Soberano", 2),
    ("VND", "704", "Dong", 0),
    ("VUV", "548", "Vatu", 0),
    ("WST", "882", "Tala", 2),
    ("XAD", "396", "Arab Accounting Dinar", 2),
    ("XAG", "961", "Silver", None),
    ("XAF", "950", "CFA Franc BEAC", 0),
    ("XAU", "959", "Gold", None),
    (
        "XBA",
        "955",
        "Bond Markets Unit European Composite Unit (EURCO)",
        None,
    ),
    (
        "XBB",
        "956",
        "Bond Markets Unit European Monetary Unit (E.M.U.-6)",
        None,
    ),
    (
        "XBC",
        "957",
        "Bond Markets Unit European Unit of Account 9 (E.U.A.-9)",
        None,
    ),
    (
        "XBD",
        "958",
        "Bond Markets Unit European Unit of Account 17 (E.U.A.-17)",
        None,
    ),
    ("XCD", "951", "East Caribbean Dollar", 2),
    ("XCG", "532", "Caribbean Guilder", 2),
    ("XDR", "960", "SDR (Special Drawing Right)", None),
    ("XOF", "952", "CFA Franc BCEAO", 0),
    ("XPD", "964", "Palladium", None),
    ("XPF", "953", "CFP Franc", 0),
    ("XPT", "962", "Platinum", None),
    ("XSU", "994", "Sucre", None),
    ("XTS", "963", "Codes specifically reserved for testing purposes", None),
    ("XUA", "965", "ADB Unit of Account", None),
    ("XXX", "999", "The codes assigned for transactions where no currency is involved", None),
    ("YER", "886", "Yemeni Rial", 2),
    ("ZAR", "710", "Rand", 2),
    ("ZMW", "967", "Zambian Kwacha", 2),
    ("ZWG", "924", "Zimbabwe Gold", 2),
)

FUND_CODES = frozenset({"BOV", "CHE", "CHW", "CLF", "COU", "MXV", "USN", "UYI", "UYW"})
ACCOUNTING_UNIT_CODES = frozenset({"XAD", "XBA", "XBB", "XBC", "XBD", "XDR", "XSU", "XUA"})
PRECIOUS_METAL_CODES = frozenset({"XAG", "XAU", "XPD", "XPT"})
TESTING_CODES = frozenset({"XTS"})
NO_CURRENCY_CODES = frozenset({"XXX"})

STORE_CURRENCY_TABLES = (
    "store_currency_settings",
    "store_enabled_currencies",
    "price_lists",
)


def _classification_for(code: str) -> str:
    if code in FUND_CODES:
        return "fund"
    if code in ACCOUNTING_UNIT_CODES:
        return "accounting_unit"
    if code in PRECIOUS_METAL_CODES:
        return "precious_metal"
    if code in TESTING_CODES:
        return "testing"
    if code in NO_CURRENCY_CODES:
        return "no_currency"
    return "currency"


def upgrade() -> None:
    op.create_table(
        "currencies",
        sa.Column("code", sa.String(length=3), nullable=False),
        sa.Column("numeric_code", sa.String(length=3), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("minor_unit_count", sa.SmallInteger(), nullable=True),
        sa.Column("classification", sa.String(length=30), nullable=False),
        sa.Column("is_storefront_selectable", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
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
        sa.CheckConstraint("code ~ '^[A-Z]{3}$'", name="code_format"),
        sa.CheckConstraint("numeric_code ~ '^[0-9]{3}$'", name="numeric_code_format"),
        sa.CheckConstraint("name = btrim(name) AND name <> ''", name="name_nonempty"),
        sa.CheckConstraint(
            "minor_unit_count IS NULL OR minor_unit_count BETWEEN 0 AND 4",
            name="minor_unit_count_supported",
        ),
        sa.CheckConstraint(
            "classification IN ('currency', 'fund', 'accounting_unit', "
            "'precious_metal', 'testing', 'no_currency', 'other')",
            name="classification_allowed",
        ),
        sa.CheckConstraint(
            "NOT is_storefront_selectable OR "
            "(classification = 'currency' AND minor_unit_count IS NOT NULL)",
            name="storefront_selectable_is_currency",
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.PrimaryKeyConstraint("code", name="pk_currencies"),
        sa.UniqueConstraint("numeric_code", name="uq_currencies_numeric_code"),
    )
    op.create_index(
        "ix_currencies_storefront_code",
        "currencies",
        ["is_active", "is_storefront_selectable", "code"],
    )
    op.create_index(
        "ix_currencies_storefront_name",
        "currencies",
        ["is_active", "is_storefront_selectable", "name"],
    )

    currencies = sa.table(
        "currencies",
        sa.column("code", sa.String()),
        sa.column("numeric_code", sa.String()),
        sa.column("name", sa.String()),
        sa.column("minor_unit_count", sa.SmallInteger()),
        sa.column("classification", sa.String()),
        sa.column("is_storefront_selectable", sa.Boolean()),
    )
    op.bulk_insert(
        currencies,
        [
            {
                "code": code,
                "numeric_code": numeric_code,
                "name": name,
                "minor_unit_count": minor_unit_count,
                "classification": _classification_for(code),
                "is_storefront_selectable": _classification_for(code) == "currency",
            }
            for code, numeric_code, name, minor_unit_count in CURRENCIES
        ],
    )

    op.create_table(
        "store_currency_settings",
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("default_currency_code", sa.String(length=3), nullable=False),
        sa.Column("configured_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.ForeignKeyConstraint(
            ["configured_by_user_id"],
            ["users.id"],
            name="fk_store_currency_settings_configured_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["default_currency_code"],
            ["currencies.code"],
            name="fk_store_currency_settings_default_currency_code_currencies",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_store_currency_settings_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("store_id", name="pk_store_currency_settings"),
    )
    op.create_index(
        "ix_store_currency_settings_default_currency_code",
        "store_currency_settings",
        ["default_currency_code"],
    )
    op.create_index(
        "ix_store_currency_settings_configured_by_user_id",
        "store_currency_settings",
        ["configured_by_user_id"],
    )

    op.create_table(
        "store_enabled_currencies",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column(
            "enabled_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("enabled_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disabled_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.CheckConstraint("status IN ('active', 'disabled')", name="status_allowed"),
        sa.CheckConstraint("enabled_at >= created_at", name="enabled_at_not_before_created_at"),
        sa.CheckConstraint(
            "(status = 'active' AND disabled_at IS NULL AND disabled_by_user_id IS NULL) "
            "OR (status = 'disabled' AND disabled_at IS NOT NULL "
            "AND disabled_by_user_id IS NOT NULL)",
            name="status_matches_disabled_fields",
        ),
        sa.CheckConstraint(
            "disabled_at IS NULL OR disabled_at >= enabled_at",
            name="disabled_at_not_before_enabled_at",
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.ForeignKeyConstraint(
            ["currency_code"],
            ["currencies.code"],
            name="fk_store_enabled_currencies_currency_code_currencies",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["disabled_by_user_id"],
            ["users.id"],
            name="fk_store_enabled_currencies_disabled_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["enabled_by_user_id"],
            ["users.id"],
            name="fk_store_enabled_currencies_enabled_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_store_enabled_currencies_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_store_enabled_currencies"),
        sa.UniqueConstraint(
            "store_id", "currency_code", name="uq_store_enabled_currencies_store_code"
        ),
    )
    op.create_index(
        "ix_store_enabled_currencies_store_status",
        "store_enabled_currencies",
        ["store_id", "status"],
    )
    op.create_index(
        "ix_store_enabled_currencies_currency_code",
        "store_enabled_currencies",
        ["currency_code"],
    )

    op.create_table(
        "price_lists",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), server_default=sa.text("uuidv7()"), nullable=False
        ),
        sa.Column("store_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("currency_code", sa.String(length=3), nullable=False),
        sa.Column(
            "status", sa.String(length=20), server_default=sa.text("'active'"), nullable=False
        ),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("status IN ('active', 'archived')", name="status_allowed"),
        sa.CheckConstraint(
            "(status = 'active' AND archived_at IS NULL) "
            "OR (status = 'archived' AND archived_at IS NOT NULL)",
            name="status_matches_archived_at",
        ),
        sa.CheckConstraint(
            "archived_at IS NULL OR archived_at >= created_at",
            name="archived_at_not_before_created_at",
        ),
        sa.CheckConstraint("updated_at >= created_at", name="updated_at_not_before_created_at"),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name="fk_price_lists_created_by_user_id_users",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["currency_code"],
            ["currencies.code"],
            name="fk_price_lists_currency_code_currencies",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_price_lists_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_price_lists"),
    )
    op.create_index("ix_price_lists_store_currency", "price_lists", ["store_id", "currency_code"])
    op.create_index(
        "uq_price_lists_default_per_store",
        "price_lists",
        ["store_id"],
        unique=True,
        postgresql_where=sa.text("is_default AND archived_at IS NULL"),
    )

    op.execute(sa.text("GRANT SELECT ON TABLE currencies TO commerce_runtime"))
    for table_name in STORE_CURRENCY_TABLES:
        op.execute(sa.text(f'GRANT SELECT, INSERT ON TABLE "{table_name}" TO commerce_runtime'))


def downgrade() -> None:
    for table_name in reversed(STORE_CURRENCY_TABLES):
        op.execute(sa.text(f'REVOKE ALL PRIVILEGES ON TABLE "{table_name}" FROM commerce_runtime'))
    op.execute(sa.text("REVOKE ALL PRIVILEGES ON TABLE currencies FROM commerce_runtime"))
    op.drop_table("price_lists")
    op.drop_table("store_enabled_currencies")
    op.drop_table("store_currency_settings")
    op.drop_table("currencies")
