"""法规问答记录 Prompt 版本：反馈统计按版本分组

Revision ID: 0044_law_qa_prompt_version
Revises: 0043_law_source_diff
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0044_law_qa_prompt_version"
down_revision = "0043_law_source_diff"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_qa_records",
        sa.Column(
            "prompt_version", sa.String(length=64), nullable=False, server_default=""
        ),
    )
    # 旧记录只把 Prompt 版本存在 result JSON 里，按方言回填一次，历史统计才可分版本
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "UPDATE law_qa_records SET prompt_version = "
            "COALESCE(result ->> 'prompt_version', '')"
        )
    else:
        op.execute(
            "UPDATE law_qa_records SET prompt_version = "
            "COALESCE(json_extract(result, '$.prompt_version'), '')"
        )


def downgrade() -> None:
    op.drop_column("law_qa_records", "prompt_version")