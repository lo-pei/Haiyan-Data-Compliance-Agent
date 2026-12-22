"""knowledge base: account-scoped cloud notes, revisions and retrieval chunks

Revision ID: 0083_knowledge_base
Revises: 0082_assistant_skills
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0083_knowledge_base"
down_revision = "0082_assistant_skills"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_bases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=False, server_default=""),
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
        sa.UniqueConstraint(
            "tenant_id", "user_id", "name", name="uq_knowledge_bases_owner_name"
        ),
    )
    op.create_index("ix_knowledge_bases_tenant_id", "knowledge_bases", ["tenant_id"])
    op.create_index("ix_knowledge_bases_user_id", "knowledge_bases", ["user_id"])
    op.create_index(
        "ix_knowledge_bases_owner_updated",
        "knowledge_bases",
        ["tenant_id", "user_id", "updated_at"],
    )

    op.create_table(
        "knowledge_notes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "kb_id",
            sa.String(length=36),
            sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("folder", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column(
            "extra_frontmatter", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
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
        sa.UniqueConstraint("kb_id", "title", name="uq_knowledge_notes_kb_title"),
    )
    op.create_index("ix_knowledge_notes_tenant_id", "knowledge_notes", ["tenant_id"])
    op.create_index("ix_knowledge_notes_user_id", "knowledge_notes", ["user_id"])
    op.create_index("ix_knowledge_notes_kb_id", "knowledge_notes", ["kb_id"])
    op.create_index(
        "ix_knowledge_notes_kb_folder", "knowledge_notes", ["kb_id", "folder"]
    )

    op.create_table(
        "knowledge_note_revisions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("kb_id", sa.String(length=36), nullable=False),
        sa.Column(
            "note_id",
            sa.String(length=36),
            sa.ForeignKey("knowledge_notes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("folder", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("aliases", sa.JSON(), nullable=False),
        sa.Column(
            "extra_frontmatter", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("saved_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "saved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_knowledge_note_revisions_tenant_id",
        "knowledge_note_revisions",
        ["tenant_id"],
    )
    op.create_index(
        "ix_knowledge_note_revisions_user_id", "knowledge_note_revisions", ["user_id"]
    )
    op.create_index(
        "ix_knowledge_note_revisions_kb_id", "knowledge_note_revisions", ["kb_id"]
    )
    op.create_index(
        "ix_knowledge_note_revisions_note_id", "knowledge_note_revisions", ["note_id"]
    )
    op.create_index(
        "ix_knowledge_revisions_note_saved",
        "knowledge_note_revisions",
        ["note_id", "saved_at"],
    )

    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "kb_id",
            sa.String(length=36),
            sa.ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "note_id",
            sa.String(length=36),
            sa.ForeignKey("knowledge_notes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("heading", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("char_start", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("char_end", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_knowledge_chunks_tenant_id", "knowledge_chunks", ["tenant_id"])
    op.create_index("ix_knowledge_chunks_user_id", "knowledge_chunks", ["user_id"])
    op.create_index("ix_knowledge_chunks_kb_id", "knowledge_chunks", ["kb_id"])
    op.create_index("ix_knowledge_chunks_note_id", "knowledge_chunks", ["note_id"])
    op.create_index(
        "ix_knowledge_chunks_kb_note", "knowledge_chunks", ["kb_id", "note_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_knowledge_chunks_kb_note", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_note_id", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_kb_id", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_user_id", table_name="knowledge_chunks")
    op.drop_index("ix_knowledge_chunks_tenant_id", table_name="knowledge_chunks")
    op.drop_table("knowledge_chunks")

    op.drop_index(
        "ix_knowledge_revisions_note_saved", table_name="knowledge_note_revisions"
    )
    op.drop_index(
        "ix_knowledge_note_revisions_note_id", table_name="knowledge_note_revisions"
    )
    op.drop_index(
        "ix_knowledge_note_revisions_kb_id", table_name="knowledge_note_revisions"
    )
    op.drop_index(
        "ix_knowledge_note_revisions_user_id", table_name="knowledge_note_revisions"
    )
    op.drop_index(
        "ix_knowledge_note_revisions_tenant_id", table_name="knowledge_note_revisions"
    )
    op.drop_table("knowledge_note_revisions")

    op.drop_index("ix_knowledge_notes_kb_folder", table_name="knowledge_notes")
    op.drop_index("ix_knowledge_notes_kb_id", table_name="knowledge_notes")
    op.drop_index("ix_knowledge_notes_user_id", table_name="knowledge_notes")
    op.drop_index("ix_knowledge_notes_tenant_id", table_name="knowledge_notes")
    op.drop_table("knowledge_notes")

    op.drop_index("ix_knowledge_bases_owner_updated", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_user_id", table_name="knowledge_bases")
    op.drop_index("ix_knowledge_bases_tenant_id", table_name="knowledge_bases")
    op.drop_table("knowledge_bases")
