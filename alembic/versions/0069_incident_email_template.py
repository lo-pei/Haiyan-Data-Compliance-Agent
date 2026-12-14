"""incident email template

Revision ID: 0069_incident_email_template
Revises: 0068_product_reviewer_note_ignored
Create Date: 2026-12-14
"""

import sqlalchemy as sa

from alembic import op

revision = "0069_incident_email_template"
down_revision = "0068_product_reviewer_note_ignored"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tenant_settings") as batch:
        batch.add_column(sa.Column("incident_email_template", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tenant_settings") as batch:
        batch.drop_column("incident_email_template")
