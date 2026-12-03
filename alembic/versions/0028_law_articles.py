"""法规条文表

Revision ID: 0028_law_articles
Revises: 0027_archive_deliveries
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0028_law_articles"
down_revision = "0027_archive_deliveries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_articles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("law_code", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("law_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("article_no", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("topic", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("effective_date", sa.String(length=10), nullable=False, server_default=""),
        sa.Column("source_url", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("corpus_version", sa.String(length=32), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("law_code", "article_no", name="uq_law_articles_code_no"),
    )
    op.create_index("ix_law_articles_law_code", "law_articles", ["law_code"])
    op.create_index("ix_law_articles_article_no", "law_articles", ["article_no"])


def downgrade() -> None:
    op.drop_index("ix_law_articles_article_no", table_name="law_articles")
    op.drop_index("ix_law_articles_law_code", table_name="law_articles")
    op.drop_table("law_articles")
