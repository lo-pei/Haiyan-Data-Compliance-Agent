"""进程内巡检的多副本错峰。

各巡检循环只处理「已到期」的来源或任务，一次成功检查会推进该对象的下次
到期时间，因此把多个副本的启动时刻在一个巡检周期内均匀错开，就能避免它们
在同一时刻争抢同一批到期对象。错峰是尽力而为的：不提供分布式锁或选主，
手动触发与脚本执行不受影响。
"""


def instance_start_offset(period_seconds: float, index: int, count: int) -> float:
    """第 `index` 个副本（共 `count` 个）在巡检周期内的启动偏移（秒）。

    单副本（`count <= 1`）恒为 0，行为与未引入错峰时一致；序号越界按取模
    处理，避免配置失误让巡检直接停摆。
    """
    if count <= 1:
        return 0.0
    return period_seconds * (index % count) / count