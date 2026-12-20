# 新增 订单导出 Excel 格式

> Issue：HTW-2152
> 说明：本计划根据 Issue 上下文、代码库调研和用户确认整理，供实现阶段使用。

## 1. 需求定义

- 目标：运营人员可以把订单列表导出为 Excel 文件，直接在表格软件中筛选
- 用户问题：当前只能导出 CSV，用 Excel 打开时中文乱码，需要手工转换编码
- 目标角色：订单后台的运营人员
- 预期结果：订单列表的导出菜单出现“导出 Excel”，下载的 .xlsx 文件中文显示正常
- 业务规则：
  - 列和列顺序与 CSV 导出一致
  - 文件名沿用 CSV 导出的命名规则，扩展名为 .xlsx
  - 筛选结果超过 5 万行时拒绝导出，提示缩小筛选范围（状态：PROPOSED）

## 2. 当前现状

- 当前入口：`src/orders/export_controller.py:export_orders` 处理 `GET /orders/export?format=csv`
- 当前数据流：控制器读取筛选条件，调用 `OrderQuery.filter` 取数，交给 `CsvExporter.write` 生成文件流返回
- 相关模块：
  - `src/orders/query.py:OrderQuery`
  - `src/exporters/csv_exporter.py:CsvExporter`
  - `web/orders/ExportMenu.tsx:ExportMenu`
  - `requirements.txt`
- 现有范式：`CsvExporter` 实现了 `Exporter` 接口，新格式按同一接口实现
- 现有验证方式：`tests/exporters/test_csv_exporter.py` 覆盖列顺序和转义，`tests/orders/test_export_api.py` 覆盖导出接口
- 当前限制：`src/orders/export_controller.py:export_orders` 只接受 `format=csv`，其他取值返回 400

## 3. 范围

- 包含：
  - 后端新增 `format=xlsx` 导出
  - 导出菜单新增“导出 Excel”选项
- 不包含：
  - 修复 CSV 导出的编码问题

## 4. 约束与兼容性

- API 与事件：`format` 参数新增取值 `xlsx`，`csv` 的行为不变
- 数据与旧数据：无
- 权限与范围：无
- 平台与依赖：新增依赖 `openpyxl`
- 安全与性能：无
- 旧客户端：无

## 5. 推荐方案

- 方案概述：按现有 `Exporter` 接口新增 Excel 导出器，`export_orders` 按 `format` 选择导出器，导出菜单增加对应选项。
- 关键决策：无
- 成功路径：用户点击“导出 Excel” → 前端请求 `format=xlsx` → 后端查询订单并由 Excel 导出器写出 → 浏览器下载 .xlsx 文件。
- 失败路径：`format` 为不支持的取值时返回 400 和“不支持的导出格式”，前端显示错误提示
- 边界情况：筛选结果为空时导出只有表头的文件，与 CSV 一致（`tests/exporters/test_csv_exporter.py:test_empty`）
- 流程说明：无

## 6. 文件与模块影响

| 文件或模块 | 操作 | 责任 |
| --- | --- | --- |
| 导出器模块 `src/exporters/` | 新增 | 新增 Excel 导出器，实现 `Exporter` 接口，列定义复用 `src/exporters/csv_exporter.py:CsvExporter` |
| `src/orders/export_controller.py` | 修改 | 按 `format` 选择导出器 |
| `web/orders/ExportMenu.tsx` | 修改 | 新增“导出 Excel”选项 |
| `requirements.txt` | 修改 | 新增 `openpyxl` 依赖 |

## 7. 验证与验收

### 开发验证

- 导出器和导出接口的测试通过
  - 验证：`pytest tests/exporters tests/orders`（类型：自动）

### 用户可观察结果

- 订单列表有数据时：点击“导出 Excel” → 下载 .xlsx 文件，中文正常，列和列顺序与 CSV 一致
  - 验证：用同一筛选条件分别调用 `format=xlsx` 和 `format=csv`，解析两个文件，比对表头顺序和中文单元格（类型：自动）
- 导出 Excel 时：下载文件 → 文件名与 CSV 导出相同，扩展名为 .xlsx
  - 验证：用同一筛选条件分别调用两种格式，比对响应头 `Content-Disposition` 中的文件名（类型：自动）
- 订单列表页：打开导出菜单 → 出现“导出 Excel”选项
  - 验证：在订单列表页打开导出菜单查看（类型：人工）

### 失败与边界

- 请求不支持的格式时：调用 `GET /orders/export?format=pdf` → 返回 400 和“不支持的导出格式”
  - 验证：调用 `GET /orders/export?format=pdf`，检查状态码和错误信息（类型：自动）
- 筛选结果为空时：导出 Excel → 文件只有表头
  - 验证：用空筛选结果调用 Excel 导出器，解析写出的文件，只有表头行（类型：自动）
- 筛选结果超过 5 万行时：导出 Excel → 拒绝导出，提示缩小筛选范围
  - 验证：构造超过 5 万行的筛选结果调用 `GET /orders/export?format=xlsx`，检查状态码和提示信息（类型：自动）

## 8. 风险、回滚与待确认项

- 风险与保护措施：
  - 订单量大时导出占用内存上升 → 使用 `openpyxl` 的只写模式逐行写出
- 回滚方式：回退本次提交，`format=csv` 不受影响
- 待确认项：
  - 筛选结果超过 5 万行时是否拒绝导出（影响：业务规则；阻塞：是）
