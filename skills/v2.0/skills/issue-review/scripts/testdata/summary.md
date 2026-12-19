## Issue Review：review.v1.md

- 审查：review.v1.md
- 计划：plan.v2.md
- 实现：impl.v1.md
- 分支：issue/HTW-2152
- Commit：3f9c2ab
- 结论：有阻塞问题
- 计划方向：2 项，最严重：R1（P1）：format=pdf 时仍走 CSV 导出
- 缺陷方向：1 项，最严重：D1（P0）：筛选结果为空 → `rows[0]` 抛 IndexError
- 规范方向：1 项，最严重：G1（P2）：可能的 Duplicated Code：列定义与 CsvExporter 重复

### 阻塞问题

- R1（P1）：`src/orders/export_controller.py:42`：format=pdf 时仍走 CSV 导出
- D1（P0）：`src/exporters/xlsx.py:27`：筛选结果为空 → `rows[0]` 抛 IndexError
