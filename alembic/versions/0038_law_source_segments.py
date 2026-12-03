"""法规来源段落级指纹

Revision ID: 0038_law_source_segments
Revises: 0037_alert_deliveries
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0038_law_source_segments"
down_revision = "0037_alert_deliveries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_source_watches",
        sa.Column(
            "segment_fingerprints", sa.JSON(), nullable=False, server_default="{}"
        ),
    )
    op.add_column(
        "law_source_watches",
        sa.Column("changed_sections", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("law_source_watches", "changed_sections")
    op.drop_column("law_source_watches", "segment_fingerprints")
