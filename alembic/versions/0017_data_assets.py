"""数据资产分类分级

Revision ID: 0017_data_assets
Revises: 0016_report_template_branding
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0017_data_assets"
down_revision = "0016_report_template_branding"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "datasources",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False, server_default="csv"),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(length=36), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_datasources_tenant_id", "datasources", ["tenant_id"])

    op.create_table(
        "data_assets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column(
            "source_id",
            sa.String(length=36),
            sa.ForeignKey("datasources.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("source_id", "name", name="uq_data_assets_source_name"),
    )
    op.create_index("ix_data_assets_tenant_id", "data_assets", ["tenant_id"])
    op.create_index("ix_data_assets_source_id", "data_assets", ["source_id"])

    op.create_table(
        "data_fields",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column(
            "asset_id",
            sa.String(length=36),
            sa.ForeignKey("data_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("data_type", sa.String(length=50), nullable=False, server_default=""),
        sa.Column("comment", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("sample", sa.String(length=500), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("asset_id", "name", name="uq_data_fields_asset_name"),
    )
    op.create_index("ix_data_fields_tenant_id", "data_fields", ["tenant_id"])
    op.create_index("ix_data_fields_asset_id", "data_fields", ["asset_id"])

    op.create_table(
        "classifications",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column(
            "field_id",
            sa.String(length=36),
            sa.ForeignKey("data_fields.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("level", sa.String(length=20), nullable=False, server_default="unknown"),
        sa.Column("category", sa.String(length=50), nullable=False, server_default="未识别"),
        sa.Column("rule_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column("source", sa.String(length=10), nullable=False, server_default="rule"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="auto"),
        sa.Column("reviewed_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_classifications_tenant_id", "classifications", ["tenant_id"])
    op.create_index("ix_classifications_field_id", "classifications", ["field_id"], unique=True)
    op.create_index("ix_classifications_level", "classifications", ["level"])


def downgrade() -> None:
    op.drop_index("ix_classifications_level", table_name="classifications")
    op.drop_index("ix_classifications_field_id", table_name="classifications")
    op.drop_index("ix_classifications_tenant_id", table_name="classifications")
    op.drop_table("classifications")
    op.drop_index("ix_data_fields_asset_id", table_name="data_fields")
    op.drop_index("ix_data_fields_tenant_id", table_name="data_fields")
    op.drop_table("data_fields")
    op.drop_index("ix_data_assets_source_id", table_name="data_assets")
    op.drop_index("ix_data_assets_tenant_id", table_name="data_assets")
    op.drop_table("data_assets")
    op.drop_index("ix_datasources_tenant_id", table_name="datasources")
    op.drop_table("datasources")
