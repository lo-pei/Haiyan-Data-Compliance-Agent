"""assistant agent v2: preferences, sessions, runs, events

Revision ID: 0077_assistant_agent_v2
Revises: 0076_account_profile_quota
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0077_assistant_agent_v2"
down_revision = "0076_account_profile_quota"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_preferences",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "permission_mode", sa.String(length=20), nullable=False, server_default="view"
        ),
        sa.Column(
            "model_id", sa.String(length=120), nullable=False, server_default="auto"
        ),
        sa.Column("mcp_connectors", sa.JSON(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_assistant_preferences_tenant_id",
        "assistant_preferences",
        ["tenant_id"],
    )
    op.create_index(
        "ix_assistant_preferences_user_id",
        "assistant_preferences",
        ["user_id"],
        unique=True,
    )

    op.create_table(
        "assistant_sessions",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("project", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("forked_from_id", sa.String(length=64), nullable=True),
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
    )
    op.create_index(
        "ix_assistant_sessions_tenant_id", "assistant_sessions", ["tenant_id"]
    )
    op.create_index("ix_assistant_sessions_user_id", "assistant_sessions", ["user_id"])
    op.create_index(
        "ix_assistant_sessions_owner_updated",
        "assistant_sessions",
        ["tenant_id", "user_id", "updated_at"],
    )

    op.create_table(
        "assistant_runs",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("session_id", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="running"
        ),
        sa.Column("engine", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "permission_profile",
            sa.String(length=20),
            nullable=False,
            server_default="view",
        ),
        sa.Column("intent", sa.String(length=50), nullable=False, server_default=""),
        sa.Column("num_turns", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("user_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("reply", sa.JSON(), nullable=True),
        sa.Column("trace", sa.JSON(), nullable=False),
        sa.Column(
            "error_message", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column("usage", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_assistant_runs_session_id", "assistant_runs", ["session_id"])
    op.create_index("ix_assistant_runs_tenant_id", "assistant_runs", ["tenant_id"])
    op.create_index("ix_assistant_runs_user_id", "assistant_runs", ["user_id"])
    op.create_index(
        "ix_assistant_runs_session_created",
        "assistant_runs",
        ["session_id", "created_at"],
    )

    op.create_table(
        "assistant_run_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(length=40), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("type", sa.String(length=30), nullable=False, server_default=""),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "run_id", "seq", name="uq_assistant_run_events_run_seq"
        ),
    )
    op.create_index(
        "ix_assistant_run_events_run_id", "assistant_run_events", ["run_id"]
    )
    op.create_index(
        "ix_assistant_run_events_tenant_id", "assistant_run_events", ["tenant_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_run_events_tenant_id", table_name="assistant_run_events"
    )
    op.drop_index("ix_assistant_run_events_run_id", table_name="assistant_run_events")
    op.drop_table("assistant_run_events")
    op.drop_index("ix_assistant_runs_session_created", table_name="assistant_runs")
    op.drop_index("ix_assistant_runs_user_id", table_name="assistant_runs")
    op.drop_index("ix_assistant_runs_tenant_id", table_name="assistant_runs")
    op.drop_index("ix_assistant_runs_session_id", table_name="assistant_runs")
    op.drop_table("assistant_runs")
    op.drop_index(
        "ix_assistant_sessions_owner_updated", table_name="assistant_sessions"
    )
    op.drop_index("ix_assistant_sessions_user_id", table_name="assistant_sessions")
    op.drop_index("ix_assistant_sessions_tenant_id", table_name="assistant_sessions")
    op.drop_table("assistant_sessions")
    op.drop_index(
        "ix_assistant_preferences_user_id", table_name="assistant_preferences"
    )
    op.drop_index(
        "ix_assistant_preferences_tenant_id", table_name="assistant_preferences"
    )
    op.drop_table("assistant_preferences")
