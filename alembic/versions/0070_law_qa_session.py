"""law qa session

Revision ID: 0070_law_qa_session
Revises: 0069_incident_email_template
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision = "0070_law_qa_session"
down_revision = "0069_incident_email_template"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("law_qa_records") as batch:
        batch.add_column(
            sa.Column(
                "session_id",
                sa.String(length=36),
                nullable=False,
                server_default="",
            )
        )
    op.create_index(
        "ix_law_qa_records_tenant_session",
        "law_qa_records",
        ["tenant_id", "session_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_law_qa_records_tenant_session", table_name="law_qa_records"
    )
    with op.batch_alter_table("law_qa_records") as batch:
        batch.drop_column("session_id")
