"""product reviews

Revision ID: 0061_product_reviews
Revises: 0060_audit_log_trace_id
Create Date: 2026-12-09
"""

import sqlalchemy as sa

from alembic import op

revision = "0061_product_reviews"
down_revision = "0060_audit_log_trace_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_reviews",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("input_url", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("final_url", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("source_kind", sa.String(length=16), nullable=False, server_default="url"),
        sa.Column("fetch_status", sa.String(length=16), nullable=False, server_default="skipped"),
        sa.Column("fetch_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("http_status", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("html_sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("snapshot_gzip", sa.LargeBinary(), nullable=True),
        sa.Column("snapshot_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fetch_meta", sa.JSON(), nullable=False),
        sa.Column("page_title", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("page_text_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("policy_found", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("policy_url", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("policy_status", sa.String(length=20), nullable=False, server_default="unknown"),
        sa.Column("policy_sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("policy_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "document_id",
            sa.String(length=36),
            sa.ForeignKey("documents.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "review_id",
            sa.String(length=36),
            sa.ForeignKey("reviews.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("verdict", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("verdict_basis", sa.JSON(), nullable=False),
        sa.Column("content_warning", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "reviewer_status", sa.String(length=20), nullable=False, server_default="none"
        ),
        sa.Column("reviewer_model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "reviewer_prompt_version", sa.String(length=40), nullable=False, server_default=""
        ),
        sa.Column("reviewer_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("reviewer_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_product_reviews_tenant_id", "product_reviews", ["tenant_id"])
    op.create_index("ix_product_reviews_document_id", "product_reviews", ["document_id"])
    op.create_index("ix_product_reviews_review_id", "product_reviews", ["review_id"])
    op.create_index(
        "ix_product_reviews_tenant_created", "product_reviews", ["tenant_id", "created_at"]
    )

    op.create_table(
        "product_observations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column(
            "product_review_id",
            sa.String(length=36),
            sa.ForeignKey("product_reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="unknown"),
        sa.Column("severity", sa.String(length=10), nullable=False, server_default="info"),
        sa.Column("evidence", sa.Text(), nullable=False, server_default=""),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("heuristic", sa.String(length=500), nullable=False, server_default=""),
        sa.Column(
            "false_positive_hint", sa.String(length=500), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "product_review_id", "key", name="uq_product_observations_review_key"
        ),
    )
    op.create_index(
        "ix_product_observations_tenant_id", "product_observations", ["tenant_id"]
    )
    op.create_index(
        "ix_product_observations_product_review_id",
        "product_observations",
        ["product_review_id"],
    )
    op.create_index(
        "ix_product_observations_tenant_review",
        "product_observations",
        ["tenant_id", "product_review_id"],
    )

    op.create_table(
        "product_reviewer_notes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column(
            "product_review_id",
            sa.String(length=36),
            sa.ForeignKey("product_reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("prompt_version", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("target_type", sa.String(length=20), nullable=False, server_default="conclusion"),
        sa.Column("target_key", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("stance", sa.String(length=16), nullable=False, server_default="support"),
        sa.Column("comment", sa.Text(), nullable=False, server_default=""),
        sa.Column("quote", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_product_reviewer_notes_tenant_id", "product_reviewer_notes", ["tenant_id"]
    )
    op.create_index(
        "ix_product_reviewer_notes_product_review_id",
        "product_reviewer_notes",
        ["product_review_id"],
    )
    op.create_index(
        "ix_product_reviewer_notes_review_run",
        "product_reviewer_notes",
        ["product_review_id", "run_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_product_reviewer_notes_review_run", table_name="product_reviewer_notes")
    op.drop_index(
        "ix_product_reviewer_notes_product_review_id", table_name="product_reviewer_notes"
    )
    op.drop_index("ix_product_reviewer_notes_tenant_id", table_name="product_reviewer_notes")
    op.drop_table("product_reviewer_notes")

    op.drop_index("ix_product_observations_tenant_review", table_name="product_observations")
    op.drop_index(
        "ix_product_observations_product_review_id", table_name="product_observations"
    )
    op.drop_index("ix_product_observations_tenant_id", table_name="product_observations")
    op.drop_table("product_observations")

    op.drop_index("ix_product_reviews_tenant_created", table_name="product_reviews")
    op.drop_index("ix_product_reviews_review_id", table_name="product_reviews")
    op.drop_index("ix_product_reviews_document_id", table_name="product_reviews")
    op.drop_index("ix_product_reviews_tenant_id", table_name="product_reviews")
    op.drop_table("product_reviews")