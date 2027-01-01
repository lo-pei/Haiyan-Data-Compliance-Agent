"""修订稿复查整单确认的追加式更正记录表

Revision ID: 0102_revision_check_amendments
Revises: 0101_tenant_time_indexes
Create Date: 2027-01-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0102_revision_check_amendments"
down_revision = "0101_tenant_time_indexes"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_revision_check_amendments_tenant_id", ["tenant_id"]),
    ("ix_revision_check_amendments_revision_check_id", ["revision_check_id"]),
    (
        "ix_revision_check_amendments_tenant_check",
        ["tenant_id", "revision_check_id"],
    ),
)


def upgrade() -> None:
    # SQLite / PostgreSQL 均支持；每次更正追加一行，不改写历史确认
    op.create_table(
        "revision_check_amendments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("revision_check_id", sa.String(length=36), nullable=False),
        sa.Column(
            "previous_decision",
            sa.String(length=16),
            nullable=False,
            server_default="",
        ),
        sa.Column("previous_note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "decision", sa.String(length=16), nullable=False, server_default=""
        ),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "amended_by", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["revision_check_id"], ["revision_checks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in INDEXES:
        op.create_index(name, "revision_check_amendments", columns)


def downgrade() -> None:
    for name, _columns in reversed(INDEXES):
        op.drop_index(name, table_name="revision_check_amendments")
    op.drop_table("revision_check_amendments")
