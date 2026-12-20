# IDCA Logo · 方向 A（校验通过 + 数据流线）

| 文件 | 说明 |
| --- | --- |
| `logo_direction_a.py` | matplotlib 生成脚本（三次贝塞尔勾形流线 + 转折处负空间圆 + 末端两节点） |
| `logo_direction_a.png` | 300 dpi 位图（脚本生成） |
| `logo_direction_a.svg` | 矢量版（脚本生成） |
| `logo_direction_a_ref.jpg` | 设计参考图（用户提供） |

重新生成（matplotlib 不列入项目依赖，用 uv 临时环境）：

```powershell
uv run --with matplotlib python docs/design/logo/logo_direction_a.py
```

输出固定写到本脚本所在目录。无显示器环境可先设 `$env:MPLBACKEND = "Agg"`。