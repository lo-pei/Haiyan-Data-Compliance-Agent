"""历史字段样例一次性脱敏。

CR-20261202-065 之前入库的样例值是明文，掩码只对之后的导入/同步生效。
本模块扫描 `data_fields.sample`，把未掩码片段按当前规则重新掩码，已含 `*`
的片段原样保留，可重复执行；默认覆盖全租户，也可只处理指定租户。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assets.masking import remask_sample_text
from idca.platform.models import DataField


async def remask_field_samples(
    session: AsyncSession, *, tenant_id: str = "", dry_run: bool = False
) -> dict:
    """重新掩码历史样例，返回扫描、变更与写入计数。

    `dry_run=True` 只统计将变更的条数，不写库；空样例不纳入扫描。
    变更判据是「重新掩码后文本不同」，因此已是掩码的数据会落到 `skipped`。
    """
    conditions = [DataField.sample != ""]
    if tenant_id:
        conditions.append(DataField.tenant_id == tenant_id)
    fields = list(await session.scalars(select(DataField).where(*conditions)))
    changed = 0
    for field in fields:
        masked = remask_sample_text(field.sample)
        if masked == field.sample:
            continue
        changed += 1
        if not dry_run:
            field.sample = masked
    if not dry_run and changed:
        await session.commit()
    return {
        "scanned": len(fields),
        "changed": changed,
        "updated": 0 if dry_run else changed,
        "dry_run": dry_run,
    }
