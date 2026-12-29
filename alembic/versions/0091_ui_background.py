"""ui background customization

Revision ID: 0091_ui_background
Revises: 0089_law_original_promulgation
Create Date: 2026-12-25
"""

import sqlalchemy as sa

from alembic import op

revision = "0091_ui_background"
down_revision = "0090_remediation_finding_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_ui_preferences",
        sa.Column(
            "background_mode",
            sa.String(length=12),
            nullable=False,
            server_default="default",
        ),
    )
    op.add_column(
        "user_ui_preferences",
        sa.Column(
            "background_color",
            sa.String(length=20),
            nullable=False,
            server_default="#f5f7f9",
        ),
    )
    op.add_column(
        "user_ui_preferences",
        sa.Column(
            "background_image",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "user_ui_preferences",
        sa.Column(
            "background_dim",
            sa.Integer(),
            nullable=False,
            server_default="55",
        ),
    )


def downgrade() -> None:
    op.drop_column("user_ui_preferences", "background_dim")
    op.drop_column("user_ui_preferences", "background_image")
    op.drop_column("user_ui_preferences", "background_color")
    op.drop_column("user_ui_preferences", "background_mode")
