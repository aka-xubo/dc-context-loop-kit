## Issue Review：review.v1.md

- 审查：review.v1.md
- 计划：plan.v2.md
- 实现：impl.v1.md
- 分支：issue/HTW-2152
- Commit：3f9c2ab
- 结论：有阻塞问题
- 级别合计：P0 1 · P1 1 · P2 1 · P3 1
- 方向合计：计划 2 · 缺陷 1 · 规范 1

### 阻塞问题

- #3（P0，缺陷）：`src/exporters/xlsx.py:27`：筛选结果为空 → `rows[0]` 抛 IndexError
- #1（P1，计划）：`src/orders/export_controller.py:42`：format=pdf 时仍走 CSV 导出
