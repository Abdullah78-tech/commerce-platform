"""Add typed specifications, category templates, and rich descriptions.

Revision ID: 0011
Revises: 0010
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen PostgreSQL DDL snapshot. Future ORM changes must not alter migration 0011.
TABLE_NAMES = (
    "attribute_definitions",
    "attribute_choices",
    "category_attribute_assignments",
    "product_attribute_values",
    "product_descriptions",
)
DDL = (
    (
        "CREATE TABLE attribute_definitions (\n\tstore_id UUID NOT NULL"
        ", \n\tcode VARCHAR(80) NOT NULL, \n\tname VARCHAR(160) NOT NULL,"
        " \n\thelp_text VARCHAR(1000), \n\tdata_type VARCHAR(20) NOT NULL"
        ", \n\tunit_code VARCHAR(32), \n\tstatus VARCHAR(20) DEFAULT 'act"
        "ive' NOT NULL, \n\tversion BIGINT DEFAULT 1 NOT NULL, \n\tcreate"
        "d_by_user_id UUID NOT NULL, \n\tarchived_at TIMESTAMP WITH TIM"
        "E ZONE, \n\tid UUID DEFAULT uuidv7() NOT NULL, \n\tcreated_at TI"
        "MESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, \n"
        "\tupdated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTA"
        "MP NOT NULL, \n\tCONSTRAINT pk_attribute_definitions PRIMARY K"
        "EY (id), \n\tCONSTRAINT ck_attribute_definitions_code_normaliz"
        "ed CHECK (code = lower(btrim(code)) AND code ~ '^[a-z0-9]+(?"
        ":-[a-z0-9]+)*$'), \n\tCONSTRAINT ck_attribute_definitions_name"
        "_nonempty CHECK (name = btrim(name) AND name <> ''), \n\tCONST"
        "RAINT ck_attribute_definitions_data_type_allowed CHECK (data"
        "_type IN ('short_text','long_text','integer','decimal','bool"
        "ean','date','single_choice','multiple_choice')), \n\tCONSTRAIN"
        "T ck_attribute_definitions_unit_compatible CHECK (unit_code "
        "IS NULL OR (data_type IN ('integer','decimal') AND unit_code"
        " ~ '^[a-z0-9]+(?:-[a-z0-9]+)*$')), \n\tCONSTRAINT ck_attribute"
        "_definitions_status_allowed CHECK (status IN ('active','arch"
        "ived')), \n\tCONSTRAINT ck_attribute_definitions_status_matche"
        "s_archived_at CHECK ((status = 'archived') = (archived_at IS"
        " NOT NULL)), \n\tCONSTRAINT ck_attribute_definitions_version_p"
        "ositive CHECK (version > 0), \n\tCONSTRAINT ck_attribute_defin"
        "itions_updated_at_not_before_created_at CHECK (updated_at >="
        " created_at), \n\tCONSTRAINT fk_attribute_definitions_store_id"
        "_stores FOREIGN KEY(store_id) REFERENCES stores (id) ON DELE"
        "TE RESTRICT, \n\tCONSTRAINT uq_attribute_definitions_store_id_"
        "id UNIQUE (store_id, id), \n\tCONSTRAINT uq_attribute_definiti"
        "ons_store_id_id_type UNIQUE (store_id, id, data_type), \n\tCON"
        "STRAINT uq_attribute_definitions_store_code UNIQUE (store_id"
        ", code), \n\tCONSTRAINT fk_attribute_definitions_created_by_us"
        "er_id_users FOREIGN KEY(created_by_user_id) REFERENCES users"
        " (id) ON DELETE RESTRICT\n);"
    ),
    (
        "CREATE INDEX ix_attribute_definitions_store_status_name ON a"
        "ttribute_definitions (store_id, status, name, id);"
    ),
    (
        "CREATE TABLE attribute_choices (\n\tstore_id UUID NOT NULL, \n\t"
        "attribute_definition_id UUID NOT NULL, \n\tchoice_type VARCHAR"
        "(20) NOT NULL, \n\tcode VARCHAR(80) NOT NULL, \n\tlabel VARCHAR("
        "160) NOT NULL, \n\tsort_position BIGINT DEFAULT 0 NOT NULL, \n\t"
        "status VARCHAR(20) DEFAULT 'active' NOT NULL, \n\tversion BIGI"
        "NT DEFAULT 1 NOT NULL, \n\tarchived_at TIMESTAMP WITH TIME ZON"
        "E, \n\tid UUID DEFAULT uuidv7() NOT NULL, \n\tcreated_at TIMESTA"
        "MP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, \n\tupda"
        "ted_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NO"
        "T NULL, \n\tCONSTRAINT pk_attribute_choices PRIMARY KEY (id), "
        "\n\tCONSTRAINT ck_attribute_choices_code_normalized CHECK (cod"
        "e = lower(btrim(code)) AND code ~ '^[a-z0-9]+(?:-[a-z0-9]+)*"
        "$'), \n\tCONSTRAINT ck_attribute_choices_label_nonempty CHECK "
        "(label = btrim(label) AND label <> ''), \n\tCONSTRAINT ck_attr"
        "ibute_choices_sort_position_nonnegative CHECK (sort_position"
        " >= 0), \n\tCONSTRAINT ck_attribute_choices_status_allowed CHE"
        "CK (status IN ('active','archived')), \n\tCONSTRAINT ck_attrib"
        "ute_choices_status_matches_archived_at CHECK ((status = 'arc"
        "hived') = (archived_at IS NOT NULL)), \n\tCONSTRAINT ck_attrib"
        "ute_choices_version_positive CHECK (version > 0), \n\tCONSTRAI"
        "NT ck_attribute_choices_updated_at_not_before_created_at CHE"
        "CK (updated_at >= created_at), \n\tCONSTRAINT ck_attribute_cho"
        "ices_choice_type_allowed CHECK (choice_type IN ('single_choi"
        "ce','multiple_choice')), \n\tCONSTRAINT fk_attribute_choices_s"
        "tore_definition_type FOREIGN KEY(store_id, attribute_definit"
        "ion_id, choice_type) REFERENCES attribute_definitions (store"
        "_id, id, data_type) ON DELETE RESTRICT, \n\tCONSTRAINT uq_attr"
        "ibute_choices_scope_id UNIQUE (store_id, attribute_definitio"
        "n_id, id), \n\tCONSTRAINT uq_attribute_choices_scope_code UNIQ"
        "UE (store_id, attribute_definition_id, code)\n);"
    ),
    (
        "CREATE INDEX ix_attribute_choices_definition_sort ON attribu"
        "te_choices (store_id, attribute_definition_id, sort_position"
        ", id);"
    ),
    (
        "CREATE TABLE category_attribute_assignments (\n\tstore_id UUID"
        " NOT NULL, \n\tcategory_id UUID NOT NULL, \n\tattribute_definiti"
        "on_id UUID NOT NULL, \n\trequired BOOLEAN DEFAULT false NOT NU"
        "LL, \n\tfilterable BOOLEAN DEFAULT false NOT NULL, \n\tsearchabl"
        "e BOOLEAN DEFAULT false NOT NULL, \n\tcomparable BOOLEAN DEFAU"
        "LT false NOT NULL, \n\tdisplay_group VARCHAR(80) DEFAULT 'Gene"
        "ral' NOT NULL, \n\tsort_position BIGINT DEFAULT 0 NOT NULL, \n\t"
        "assigned_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTA"
        "MP NOT NULL, \n\tremoved_at TIMESTAMP WITH TIME ZONE, \n\tid UUI"
        "D DEFAULT uuidv7() NOT NULL, \n\tCONSTRAINT pk_category_attrib"
        "ute_assignments PRIMARY KEY (id), \n\tCONSTRAINT ck_category_a"
        "ttribute_assignments_sort_position_nonnegative CHECK (sort_p"
        "osition >= 0), \n\tCONSTRAINT ck_category_attribute_assignment"
        "s_display_group_nonempty CHECK (display_group = btrim(displa"
        "y_group) AND display_group <> ''), \n\tCONSTRAINT ck_category_"
        "attribute_assignments_removal_after_assignment CHECK (remove"
        "d_at IS NULL OR removed_at >= assigned_at), \n\tCONSTRAINT fk_"
        "category_attribute_assignments_store_category FOREIGN KEY(st"
        "ore_id, category_id) REFERENCES categories (store_id, id) ON"
        " DELETE RESTRICT, \n\tCONSTRAINT fk_category_attribute_assignm"
        "ents_store_definition FOREIGN KEY(store_id, attribute_defini"
        "tion_id) REFERENCES attribute_definitions (store_id, id) ON "
        "DELETE RESTRICT\n);"
    ),
    (
        "CREATE INDEX ix_category_attribute_assignments_order ON cate"
        "gory_attribute_assignments (store_id, category_id, sort_posi"
        "tion, attribute_definition_id) WHERE removed_at IS NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_category_attribute_assignments_curren"
        "t ON category_attribute_assignments (store_id, category_id, "
        "attribute_definition_id) WHERE removed_at IS NULL;"
    ),
    (
        "CREATE TABLE product_attribute_values (\n\tstore_id UUID NOT NULL, "
        "\n\tproduct_id UUID NOT NULL, \n\tattribute_definition_id UUID NOT NU"
        "LL, \n\tvalue_type VARCHAR(20) NOT NULL, \n\tshort_text_value VARCHAR"
        "(500), \n\tlong_text_value VARCHAR(10000), \n\tinteger_value BIGINT, "
        "\n\tdecimal_value NUMERIC(18, 6), \n\tboolean_value BOOLEAN, \n\tdate_v"
        "alue DATE, \n\tchoice_id UUID, \n\tsort_position BIGINT DEFAULT 0 NOT"
        " NULL, \n\tassigned_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIM"
        "ESTAMP NOT NULL, \n\tremoved_at TIMESTAMP WITH TIME ZONE, \n\tid UUID"
        " DEFAULT uuidv7() NOT NULL, \n\tCONSTRAINT pk_product_attribute_val"
        "ues PRIMARY KEY (id), \n\tCONSTRAINT ck_product_attribute_values_va"
        "lue_type_allowed CHECK (value_type IN ('short_text','long_text','"
        "integer','decimal','boolean','date','single_choice','multiple_cho"
        "ice')), \n\tCONSTRAINT ck_product_attribute_values_sort_position_no"
        "nnegative CHECK (sort_position >= 0), \n\tCONSTRAINT ck_product_att"
        "ribute_values_removal_after_assignment CHECK (removed_at IS NULL "
        "OR removed_at >= assigned_at), \n\tCONSTRAINT ck_product_attribute_"
        "values_short_text_nonempty CHECK (short_text_value IS NULL OR sho"
        "rt_text_value <> ''), \n\tCONSTRAINT ck_product_attribute_values_lo"
        "ng_text_nonempty CHECK (long_text_value IS NULL OR long_text_valu"
        "e <> ''), \n\tCONSTRAINT ck_product_attribute_values_typed_value_ma"
        "tches CHECK ((value_type = 'short_text' AND short_text_value IS N"
        "OT NULL AND long_text_value IS NULL AND integer_value IS NULL AND"
        " decimal_value IS NULL AND boolean_value IS NULL AND date_value I"
        "S NULL AND choice_id IS NULL) OR (value_type = 'long_text' AND lo"
        "ng_text_value IS NOT NULL AND short_text_value IS NULL AND intege"
        "r_value IS NULL AND decimal_value IS NULL AND boolean_value IS NU"
        "LL AND date_value IS NULL AND choice_id IS NULL) OR (value_type ="
        " 'integer' AND integer_value IS NOT NULL AND short_text_value IS "
        "NULL AND long_text_value IS NULL AND decimal_value IS NULL AND bo"
        "olean_value IS NULL AND date_value IS NULL AND choice_id IS NULL)"
        " OR (value_type = 'decimal' AND decimal_value IS NOT NULL AND sho"
        "rt_text_value IS NULL AND long_text_value IS NULL AND integer_val"
        "ue IS NULL AND boolean_value IS NULL AND date_value IS NULL AND c"
        "hoice_id IS NULL) OR (value_type = 'boolean' AND boolean_value IS"
        " NOT NULL AND short_text_value IS NULL AND long_text_value IS NUL"
        "L AND integer_value IS NULL AND decimal_value IS NULL AND date_va"
        "lue IS NULL AND choice_id IS NULL) OR (value_type = 'date' AND da"
        "te_value IS NOT NULL AND short_text_value IS NULL AND long_text_v"
        "alue IS NULL AND integer_value IS NULL AND decimal_value IS NULL "
        "AND boolean_value IS NULL AND choice_id IS NULL) OR (value_type I"
        "N ('single_choice','multiple_choice') AND choice_id IS NOT NULL A"
        "ND short_text_value IS NULL AND long_text_value IS NULL AND integ"
        "er_value IS NULL AND decimal_value IS NULL AND boolean_value IS N"
        "ULL AND date_value IS NULL)), \n\tCONSTRAINT fk_product_attribute_v"
        "alues_store_product FOREIGN KEY(store_id, product_id) REFERENCES "
        "products (store_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_produ"
        "ct_attribute_values_store_definition_type FOREIGN KEY(store_id, a"
        "ttribute_definition_id, value_type) REFERENCES attribute_definiti"
        "ons (store_id, id, data_type) ON DELETE RESTRICT, \n\tCONSTRAINT fk"
        "_product_attribute_values_store_definition_choice FOREIGN KEY(sto"
        "re_id, attribute_definition_id, choice_id) REFERENCES attribute_c"
        "hoices (store_id, attribute_definition_id, id) ON DELETE RESTRICT"
        "\n);"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_boolean ON product_"
        "attribute_values (store_id, attribute_definition_id, boolean"
        "_value, product_id) WHERE removed_at IS NULL AND boolean_val"
        "ue IS NOT NULL;"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_choice ON product_a"
        "ttribute_values (store_id, attribute_definition_id, choice_i"
        "d, product_id) WHERE removed_at IS NULL AND choice_id IS NOT"
        " NULL;"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_date ON product_att"
        "ribute_values (store_id, attribute_definition_id, date_value"
        ", product_id) WHERE removed_at IS NULL AND date_value IS NOT"
        " NULL;"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_decimal ON product_"
        "attribute_values (store_id, attribute_definition_id, decimal"
        "_value, product_id) WHERE removed_at IS NULL AND decimal_val"
        "ue IS NOT NULL;"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_integer ON product_"
        "attribute_values (store_id, attribute_definition_id, integer"
        "_value, product_id) WHERE removed_at IS NULL AND integer_val"
        "ue IS NOT NULL;"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_product ON product_"
        "attribute_values (store_id, product_id, attribute_definition"
        "_id, sort_position) WHERE removed_at IS NULL;"
    ),
    (
        "CREATE INDEX ix_product_attribute_values_short_text ON produ"
        "ct_attribute_values (store_id, attribute_definition_id, shor"
        "t_text_value, product_id) WHERE removed_at IS NULL AND short"
        "_text_value IS NOT NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_product_attribute_values_current_choi"
        "ce ON product_attribute_values (store_id, product_id, attrib"
        "ute_definition_id, choice_id) WHERE removed_at IS NULL AND v"
        "alue_type = 'multiple_choice';"
    ),
    (
        "CREATE UNIQUE INDEX uq_product_attribute_values_current_scal"
        "ar ON product_attribute_values (store_id, product_id, attrib"
        "ute_definition_id) WHERE removed_at IS NULL AND value_type <"
        "> 'multiple_choice';"
    ),
    (
        "CREATE TABLE product_descriptions (\n\tstore_id UUID NOT NULL,"
        " \n\tproduct_id UUID NOT NULL, \n\tdocument JSONB NOT NULL, \n\tsc"
        "hema_version BIGINT DEFAULT 1 NOT NULL, \n\tplain_text TEXT NO"
        "T NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE DEFAULT CURREN"
        "T_TIMESTAMP NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE "
        "DEFAULT CURRENT_TIMESTAMP NOT NULL, \n\tCONSTRAINT pk_product_"
        "descriptions PRIMARY KEY (store_id, product_id), \n\tCONSTRAIN"
        "T fk_product_descriptions_store_product FOREIGN KEY(store_id"
        ", product_id) REFERENCES products (store_id, id) ON DELETE R"
        "ESTRICT, \n\tCONSTRAINT ck_product_descriptions_schema_version"
        "_supported CHECK (schema_version = 1), \n\tCONSTRAINT ck_produ"
        "ct_descriptions_document_size_bounded CHECK (octet_length(do"
        "cument::text) <= 65536), \n\tCONSTRAINT ck_product_description"
        "s_plain_text_bounded CHECK (length(plain_text) <= 50000), \n\t"
        "CONSTRAINT ck_product_descriptions_updated_at_not_before_cre"
        "ated_at CHECK (updated_at >= created_at)\n);"
    ),
)


def upgrade() -> None:
    for statement in DDL:
        op.execute(sa.text(statement))

    op.execute(
        sa.text("""
        WITH legacy AS (
        SELECT store_id, id, description,
            CASE WHEN description IS NULL OR description = ''
                THEN '{"type":"doc","content":[]}'::jsonb
                ELSE jsonb_build_object('type', 'doc', 'content',
                    jsonb_build_array(jsonb_build_object('type', 'paragraph', 'content',
                        jsonb_build_array(jsonb_build_object(
                            'type', 'text', 'text', description)))))
            END AS document
        FROM products
        )
        INSERT INTO product_descriptions
            (store_id, product_id, document, schema_version, plain_text)
        SELECT store_id, id, document, 1, COALESCE(description, '')
        FROM legacy
        WHERE length(COALESCE(description, '')) <= 50000
          AND octet_length(document::text) <= 65536
    """)
    )

    for table in TABLE_NAMES:
        op.execute(sa.text(f"GRANT SELECT, INSERT ON TABLE {table} TO commerce_runtime"))
    updates = {
        "attribute_definitions": "name, help_text, status, version, updated_at, archived_at",
        "attribute_choices": "label, sort_position, status, version, updated_at, archived_at",
        "category_attribute_assignments": "removed_at",
        "product_attribute_values": "removed_at",
        "product_descriptions": "document, plain_text, updated_at",
    }
    for table, columns in updates.items():
        op.execute(sa.text(f"GRANT UPDATE ({columns}) ON TABLE {table} TO commerce_runtime"))


def downgrade() -> None:
    for table in reversed(TABLE_NAMES):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_runtime"))
        op.execute(sa.text(f"DROP TABLE {table}"))
