"""自定义分级规则变更快照

Revision ID: 0026_classification_rule_versions
Revises: 0025_decision_restore
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0026_classification_rule_versions"
down_revision = "0025_decision_restore"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "classification_rule_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("matrix_id", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column(
            "actor_email", sa.String(length=120), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "version", name="uq_classification_rule_versions_tenant_version"
        ),
    )
    op.create_index(
        "ix_classification_rule_versions_tenant_id",
        "classification_rule_versions",
        ["tenant_id"],
    )
    op.create_index(
        "ix_classification_rule_versions_tenant_created",
        "classification_rule_versions",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_classification_rule_versions_tenant_created",
        table_name="classification_rule_versions",
    )
    op.drop_index(
        "ix_classification_rule_versions_tenant_id",
        table_name="classification_rule_versions",
    )
    op.drop_table("classification_rule_versions")
