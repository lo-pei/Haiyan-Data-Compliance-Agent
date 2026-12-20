"""IDCA Logo 方向 A：校验通过 + 数据流线。

运行：
    uv run --with matplotlib python docs/design/logo/logo_direction_a.py
输出固定写到本脚本所在目录：logo_direction_a.png 与 logo_direction_a.svg。
"""

import pathlib

import matplotlib.patches as patches
import matplotlib.pyplot as plt
from matplotlib.path import Path


def create_logo(ax, scale=1.0, color="black"):
    """绘制方向A Logo：校验通过 + 数据流线"""
    # ========== 主路径（勾形流线） ==========
    # 使用三次贝塞尔曲线近似原图的柔和勾形
    verts = [
        # 起点（左下圆润端）
        (0.18, 0.32),
        # 第一段：向上再向右
        (0.12, 0.48), (0.22, 0.68), (0.38, 0.72),
        # 经过转折前
        (0.52, 0.75), (0.62, 0.70), (0.68, 0.62),
        # 转折处（形成负空间圆的位置）
        (0.74, 0.55), (0.78, 0.48), (0.72, 0.42),
        # 向下再向右延伸
        (0.65, 0.38), (0.58, 0.35), (0.55, 0.28),
        # 末端小勾
        (0.58, 0.22), (0.65, 0.18), (0.72, 0.22),
    ]

    codes = [
        Path.MOVETO,
        Path.CURVE4, Path.CURVE4, Path.CURVE4,
        Path.CURVE4, Path.CURVE4, Path.CURVE4,
        Path.CURVE4, Path.CURVE4, Path.CURVE4,
        Path.CURVE4, Path.CURVE4, Path.CURVE4,
        Path.CURVE4, Path.CURVE4, Path.CURVE4,
    ]

    path = Path(verts, codes)

    # 主粗线（等宽圆角）
    patch = patches.PathPatch(
        path,
        facecolor="none",
        edgecolor=color,
        linewidth=28 * scale,
        capstyle="round",
        joinstyle="round",
        zorder=1,
    )
    ax.add_patch(patch)

    # ========== 转折处的圆形负空间 ==========
    # 先画一个稍大的实心圆覆盖，再挖空
    neg_center = (0.70, 0.58)
    neg_radius = 0.055 * scale

    # 外圈（与主线融合）
    outer = patches.Circle(
        neg_center, neg_radius * 1.35,
        facecolor=color, edgecolor="none", zorder=2,
    )
    ax.add_patch(outer)

    # 负空间（白色圆）
    inner = patches.Circle(
        neg_center, neg_radius * 0.72,
        facecolor="white", edgecolor="none", zorder=3,
    )
    ax.add_patch(inner)

    # ========== 末端两个小节点 ==========
    # 节点1（主末端）
    node1 = patches.Circle(
        (0.78, 0.18), 0.038 * scale,
        facecolor=color, edgecolor="none", zorder=4,
    )
    ax.add_patch(node1)

    # 节点2（稍偏上的小节点）
    node2 = patches.Circle(
        (0.86, 0.28), 0.032 * scale,
        facecolor=color, edgecolor="none", zorder=4,
    )
    ax.add_patch(node2)


# ========== 画布设置 ==========
fig, ax = plt.subplots(figsize=(8, 8), facecolor="white")
ax.set_xlim(0, 1)
ax.set_ylim(0, 1)
ax.set_aspect("equal")
ax.axis("off")

create_logo(ax, scale=1.0, color="#000000")

OUT_DIR = pathlib.Path(__file__).resolve().parent

plt.tight_layout(pad=0.5)
plt.savefig(OUT_DIR / "logo_direction_a.png", dpi=300, bbox_inches="tight",
            facecolor="white", edgecolor="none")
plt.savefig(OUT_DIR / "logo_direction_a.svg", bbox_inches="tight",
            facecolor="white", edgecolor="none")  # 矢量版本
plt.show()

print("已生成：logo_direction_a.png 和 logo_direction_a.svg")