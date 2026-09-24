"""Add secure store-owned product and variant media.

Revision ID: 0012
Revises: 0011
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE_NAMES = ("media_assets", "product_media_assignments", "variant_media_assignments")

# Frozen PostgreSQL DDL snapshot; ORM changes must not alter this migration.
DDL = (
    (
        "CREATE TABLE media_assets (\n\tstore_id UUID NOT NULL, \n\tcreated_by_user"
        "_id UUID NOT NULL, \n\tstatus VARCHAR(20) DEFAULT 'processing' NOT NULL,"
        " \n\tversion BIGINT DEFAULT 1 NOT NULL, \n\tstorage_provider VARCHAR(20) N"
        "OT NULL, \n\tstorage_key VARCHAR(128) NOT NULL, \n\tchecksum_sha256 VARCHA"
        "R(64), \n\tmime_type VARCHAR(32), \n\tbyte_size BIGINT, \n\twidth BIGINT, \n\t"
        "height BIGINT, \n\tfailure_code VARCHAR(32), \n\tready_at TIMESTAMP WITH T"
        "IME ZONE, \n\tfailed_at TIMESTAMP WITH TIME ZONE, \n\tarchived_at TIMESTAM"
        "P WITH TIME ZONE, \n\tid UUID DEFAULT uuidv7() NOT NULL, \n\tcreated_at TI"
        "MESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, \n\tupdated_a"
        "t TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP NOT NULL, \n\tCONST"
        "RAINT pk_media_assets PRIMARY KEY (id), \n\tCONSTRAINT ck_media_assets_s"
        "tatus_allowed CHECK (status IN ('processing', 'ready', 'failed', 'arch"
        "ived')), \n\tCONSTRAINT ck_media_assets_version_positive CHECK (version "
        "> 0), \n\tCONSTRAINT ck_media_assets_storage_provider_allowed CHECK (sto"
        "rage_provider IN ('local', 'object')), \n\tCONSTRAINT ck_media_assets_st"
        "orage_key_opaque CHECK (storage_key ~ '^[a-f0-9]{32}/[a-f0-9]{32}\\.(jp"
        "g|png|webp)$'), \n\tCONSTRAINT ck_media_assets_mime_type_allowed CHECK ("
        "mime_type IS NULL OR mime_type IN ('image/jpeg','image/png','image/web"
        "p')), \n\tCONSTRAINT ck_media_assets_checksum_format CHECK (checksum_sha"
        "256 IS NULL OR checksum_sha256 ~ '^[a-f0-9]{64}$'), \n\tCONSTRAINT ck_me"
        "dia_assets_byte_size_bounded CHECK (byte_size IS NULL OR byte_size BET"
        "WEEN 1 AND 5242880), \n\tCONSTRAINT ck_media_assets_dimensions_bounded C"
        "HECK ((width IS NULL AND height IS NULL) OR (width BETWEEN 1 AND 4096 "
        "AND height BETWEEN 1 AND 4096 AND width::bigint * height::bigint <= 16"
        "000000)), \n\tCONSTRAINT ck_media_assets_failure_code_allowed CHECK (fai"
        "lure_code IS NULL OR failure_code IN ('invalid_image','unsupported_for"
        "mat','too_large','processing_timeout','storage_failure')), \n\tCONSTRAIN"
        "T ck_media_assets_lifecycle_valid CHECK ((status = 'ready' AND ready_a"
        "t IS NOT NULL AND failed_at IS NULL AND archived_at IS NULL AND failur"
        "e_code IS NULL AND checksum_sha256 IS NOT NULL AND mime_type IS NOT NU"
        "LL AND byte_size IS NOT NULL AND width IS NOT NULL AND height IS NOT N"
        "ULL) OR (status = 'processing' AND ready_at IS NULL AND failed_at IS N"
        "ULL AND archived_at IS NULL AND failure_code IS NULL) OR (status = 'fa"
        "iled' AND failed_at IS NOT NULL AND ready_at IS NULL AND archived_at I"
        "S NULL AND failure_code IS NOT NULL) OR (status = 'archived' AND archi"
        "ved_at IS NOT NULL)), \n\tCONSTRAINT ck_media_assets_updated_after_creat"
        "ed CHECK (updated_at >= created_at), \n\tCONSTRAINT ck_media_assets_read"
        "y_after_created CHECK (ready_at IS NULL OR ready_at >= created_at), \n\t"
        "CONSTRAINT ck_media_assets_failed_after_created CHECK (failed_at IS NU"
        "LL OR failed_at >= created_at), \n\tCONSTRAINT ck_media_assets_archived_"
        "after_created CHECK (archived_at IS NULL OR archived_at >= created_at)"
        ", \n\tCONSTRAINT uq_media_assets_store_id_id UNIQUE (store_id, id), \n\tCO"
        "NSTRAINT uq_media_assets_storage_key UNIQUE (storage_provider, storage"
        "_key), \n\tCONSTRAINT fk_media_assets_store FOREIGN KEY(store_id) REFERE"
        "NCES stores (id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_media_assets_crea"
        "tor FOREIGN KEY(created_by_user_id) REFERENCES users (id) ON DELETE RE"
        "STRICT\n);"
    ),
    ("CREATE INDEX ix_media_assets_store_status_id ON media_assets (store_id, status, id);"),
    (
        "CREATE TABLE product_media_assignments (\n\tstore_id UUID NOT NULL, \n\tpr"
        "oduct_id UUID NOT NULL, \n\tasset_id UUID NOT NULL, \n\tsort_position BIGI"
        "NT NOT NULL, \n\tis_primary BOOLEAN NOT NULL, \n\talt_text VARCHAR(300) NO"
        "T NULL, \n\tassigned_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTA"
        "MP NOT NULL, \n\tremoved_at TIMESTAMP WITH TIME ZONE, \n\tid UUID DEFAULT "
        "uuidv7() NOT NULL, \n\tCONSTRAINT pk_product_media_assignments PRIMARY K"
        "EY (id), \n\tCONSTRAINT fk_product_media_store_product FOREIGN KEY(store"
        "_id, product_id) REFERENCES products (store_id, id) ON DELETE RESTRICT"
        ", \n\tCONSTRAINT fk_product_media_store_asset FOREIGN KEY(store_id, asse"
        "t_id) REFERENCES media_assets (store_id, id) ON DELETE RESTRICT, \n\tCON"
        "STRAINT ck_product_media_assignments_sort_position_nonnegative CHECK ("
        "sort_position >= 0), \n\tCONSTRAINT ck_product_media_assignments_alt_tex"
        "t_valid CHECK (alt_text = btrim(alt_text) AND alt_text <> ''), \n\tCONST"
        "RAINT ck_product_media_assignments_removal_after_assignment CHECK (rem"
        "oved_at IS NULL OR removed_at >= assigned_at)\n);"
    ),
    (
        "CREATE INDEX ix_product_media_current_order ON product_media_assignmen"
        "ts (store_id, product_id, sort_position, id) WHERE removed_at IS NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_product_media_current_asset ON product_media_as"
        "signments (store_id, product_id, asset_id) WHERE removed_at IS NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_product_media_current_position ON product_media"
        "_assignments (store_id, product_id, sort_position) WHERE removed_at IS"
        " NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_product_media_current_primary ON product_media_"
        "assignments (store_id, product_id) WHERE removed_at IS NULL AND is_pri"
        "mary;"
    ),
    (
        "CREATE TABLE variant_media_assignments (\n\tstore_id UUID NOT NULL, \n\tpr"
        "oduct_id UUID NOT NULL, \n\tvariant_id UUID NOT NULL, \n\tasset_id UUID NO"
        "T NULL, \n\tsort_position BIGINT NOT NULL, \n\talt_text VARCHAR(300) NOT N"
        "ULL, \n\tassigned_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP "
        "NOT NULL, \n\tremoved_at TIMESTAMP WITH TIME ZONE, \n\tid UUID DEFAULT uui"
        "dv7() NOT NULL, \n\tCONSTRAINT pk_variant_media_assignments PRIMARY KEY "
        "(id), \n\tCONSTRAINT fk_variant_media_store_product_variant FOREIGN KEY("
        "store_id, product_id, variant_id) REFERENCES product_variants (store_i"
        "d, product_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT fk_variant_media_s"
        "tore_asset FOREIGN KEY(store_id, asset_id) REFERENCES media_assets (st"
        "ore_id, id) ON DELETE RESTRICT, \n\tCONSTRAINT ck_variant_media_assignme"
        "nts_sort_position_nonnegative CHECK (sort_position >= 0), \n\tCONSTRAINT"
        " ck_variant_media_assignments_alt_text_valid CHECK (alt_text = btrim(a"
        "lt_text) AND alt_text <> ''), \n\tCONSTRAINT ck_variant_media_assignment"
        "s_removal_after_assignment CHECK (removed_at IS NULL OR removed_at >= "
        "assigned_at)\n);"
    ),
    (
        "CREATE INDEX ix_variant_media_current_order ON variant_media_assignmen"
        "ts (store_id, product_id, variant_id, sort_position, id) WHERE removed"
        "_at IS NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_variant_media_current_asset ON variant_media_as"
        "signments (store_id, product_id, variant_id, asset_id) WHERE removed_a"
        "t IS NULL;"
    ),
    (
        "CREATE UNIQUE INDEX uq_variant_media_current_position ON variant_media"
        "_assignments (store_id, product_id, variant_id, sort_position) WHERE r"
        "emoved_at IS NULL;"
    ),
)


def upgrade() -> None:
    for statement in DDL:
        op.execute(sa.text(statement))
    for table in TABLE_NAMES:
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM PUBLIC, commerce_auth"))
        op.execute(sa.text(f"GRANT SELECT, INSERT ON TABLE {table} TO commerce_runtime"))
    op.execute(
        sa.text(
            "GRANT UPDATE (status, version, checksum_sha256, mime_type, byte_size, width, "
            "height, failure_code, ready_at, failed_at, archived_at, updated_at) "
            "ON TABLE media_assets TO commerce_runtime"
        )
    )
    op.execute(
        sa.text(
            "GRANT UPDATE (removed_at) ON TABLE product_media_assignments, "
            "variant_media_assignments TO commerce_runtime"
        )
    )


def downgrade() -> None:
    for table in reversed(TABLE_NAMES):
        op.execute(sa.text(f"REVOKE ALL PRIVILEGES ON TABLE {table} FROM commerce_runtime"))
        op.execute(sa.text(f"DROP TABLE {table}"))
