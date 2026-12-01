"""审查表：reviews、findings、evidences

Revision ID: 0004_reviews
Revises: 0003_rls
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0004_reviews"
down_revision = "0003_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reviews",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("document_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("rule_set_version", sa.String(50), nullable=False),
        sa.Column("findings_count", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_reviews_tenant_id", "reviews", ["tenant_id"])
    op.create_index("ix_reviews_document_id", "reviews", ["document_id"])

    op.create_table(
        "findings",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("review_id", sa.String(36), nullable=False),
        sa.Column("rule_id", sa.String(64), nullable=False),
        sa.Column("rule_name", sa.String(255), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("law", sa.String(200), nullable=False),
        sa.Column("article", sa.String(100), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("segment_index", sa.Integer(), nullable=True),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["review_id"], ["reviews.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_findings_tenant_id", "findings", ["tenant_id"])
    op.create_index("ix_findings_review_id", "findings", ["review_id"])
    op.create_index("ix_findings_rule_id", "findings", ["rule_id"])

    op.create_table(
        "evidences",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("finding_id", sa.String(36), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["finding_id"], ["findings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_evidences_tenant_id", "evidences", ["tenant_id"])
    op.create_index("ix_evidences_finding_id", "evidences", ["finding_id"])


def downgrade() -> None:
    op.drop_index("ix_evidences_finding_id", table_name="evidences")
    op.drop_index("ix_evidences_tenant_id", table_name="evidences")
    op.drop_table("evidences")
    op.drop_index("ix_findings_rule_id", table_name="findings")
    op.drop_index("ix_findings_review_id", table_name="findings")
    op.drop_index("ix_findings_tenant_id", table_name="findings")
    op.drop_table("findings")
    op.drop_index("ix_reviews_document_id", table_name="reviews")
    op.drop_index("ix_reviews_tenant_id", table_name="reviews")
    op.drop_table("reviews")
