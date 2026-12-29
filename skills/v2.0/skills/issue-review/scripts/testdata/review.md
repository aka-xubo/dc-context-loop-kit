## 审查结果

- 计划：plan.md
- 计划附件 ID：a-plan-1
- 实现：impl.md
- 实现附件版本：impl.md-v3
- 分支：issue/HTW-2152
- Commit：3f9c2ab
- 审查 Commit：3f9c2ab, 1a2b3c4
- 结论：有阻塞问题
- 级别合计：P0 1 · P1 1 · P2 1 · P3 1

### 规范来源

- `AGENTS.md`

### 计划

- #1（P1，漏实现）：format=pdf 时仍走 CSV 导出
  - 位置：`src/orders/export_controller.py:42`
  - 计划依据：失败路径：不支持的格式返回 400
  - 修复建议：在分发前校验 format 并返回 400
- #2（P3，超出范围）：新增了未要求的 `Exporter.register` 插件机制
  - 位置：`src/exporters/base.py:10`
  - 计划依据：包含：后端新增 `format=xlsx` 导出
  - 修复建议：删除注册机制，直接在控制器分发

### 缺陷

- #3（P0）：筛选结果为空 → `rows[0]` 抛 IndexError
  - 位置：`src/exporters/xlsx.py:27`
  - 影响：空结果导出返回 500
  - 修复建议：先写表头，再遍历 rows

### 规范

- #4（P2，代码异味）：可能的 Duplicated Code：列定义与 CsvExporter 重复
  - 位置：`src/exporters/xlsx.py:12`
  - 依据：Duplicated Code
  - 修复建议：抽出共享的列定义
