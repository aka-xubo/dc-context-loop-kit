## 审查结果

- 计划：plan.v2.md
- 实现：impl.v1.md
- 分支：issue/HTW-2152
- Commit：3f9c2ab
- 基准：origin/main（a1b2c3d；来源：项目仓库资源）
- 结论：有阻塞问题

### 规范来源

- `AGENTS.md`

### 计划

| 编号 | 级别 | 类型 | 位置 | 计划依据 | 问题 | 修复建议 |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | P1 | 漏实现 | src/orders/export_controller.py:42 | 失败路径：不支持的格式返回 400 | format=pdf 时仍走 CSV 导出 | 在分发前校验 format 并返回 400 |
| R2 | P3 | 超出范围 | src/exporters/base.py:10 | 包含：后端新增 `format=xlsx` 导出 | 新增了未要求的 `Exporter.register` 插件机制 | 删除注册机制，直接在控制器分发 |

### 缺陷

| 编号 | 级别 | 位置 | 触发场景 | 影响 | 修复建议 |
| --- | --- | --- | --- | --- | --- |
| D1 | P0 | src/exporters/xlsx.py:27 | 筛选结果为空 → `rows[0]` 抛 IndexError | 空结果导出返回 500 | 先写表头，再遍历 rows |

### 规范

| 编号 | 级别 | 类型 | 位置 | 依据 | 问题 | 修复建议 |
| --- | --- | --- | --- | --- | --- | --- |
| G1 | P2 | 代码异味 | src/exporters/xlsx.py:12 | Duplicated Code | 列定义与 CsvExporter 重复 | 抽出共享的列定义 |
