# 新增 订单导出 Excel 格式

> Issue：HTW-2152
> 说明：本计划根据 Issue 上下文、代码库调研和用户确认整理，供实现阶段使用。

## 1. 需求定义

- 目标：运营人员可以把订单列表导出为 Excel 文件，直接在表格软件中筛选（状态：CONFIRMED）
- 用户问题：当前只能导出 CSV，用 Excel 打开时中文乱码，需要手工转换编码
- 目标角色：订单后台的运营人员
- 预期结果：订单列表的导出菜单出现“导出 Excel”，下载的 .xlsx 文件中文显示正常，列与 CSV 导出一致（状态：CONFIRMED）

## 2. 当前现状

- 当前入口：`src/orders/export_controller.py:export_orders` 处理 `GET /orders/export?format=csv`（状态：CONFIRMED）
- 当前数据流：控制器读取筛选条件，调用 `OrderQuery.filter` 取数，交给 `CsvExporter.write` 生成文件流返回（状态：CONFIRMED）
- 相关模块：`src/orders/query.py:OrderQuery`
- 现有范式：`CsvExporter` 实现了 `Exporter` 接口，新格式按同一接口实现（状态：CONFIRMED）
- 现有验证方式：`tests/exporters/test_csv_exporter.py` 覆盖列顺序
- 当前限制：当前入口只接受 csv

## 3. 范围

- 包含：
  - 后端新增 `format=xlsx` 导出（状态：CONFIRMED）
- 不包含：
  - 无

## 4. 约束与兼容性

- API 与事件：`format` 新增取值 xlsx，csv 行为不变（状态：CONFIRMED）
- 数据与旧数据：无（状态：CONFIRMED）
- 权限与范围：无（状态：CONFIRMED）
- 平台与依赖：新增 openpyxl
- 安全与性能：无
- 旧客户端：无（状态：CONFIRMED）

## 5. 推荐方案

- 方案概述：按现有 Exporter 接口新增 Excel 导出器。
- 关键决策：
  - 导出成功后返回 xlsx 文件（状态：CONFIRMED）
- 成功路径：用户请求 xlsx 导出并下载文件
- 失败路径：不支持的格式返回 400（状态：CONFIRMED）
- 边界情况：空结果只有表头
- 流程说明：无

## 6. 文件与模块影响

| 文件或模块 | 操作 | 责任 |
| --- | --- | --- |
| 导出器模块 `src/exporters/` | 新增 | 新增 Excel 导出器 |

## 7. 验证与验收

### 开发验证

- 导出器测试通过
  - 验证：`pytest tests/exporters`（类型：自动）

### 用户可观察结果

- 订单列表有数据时：下载 .xlsx 文件，中文正常，列与 CSV 一致（状态：CONFIRMED）
  - 验证：调用 `GET /orders/export?format=xlsx`，解析响应文件（类型：自动）
- 订单列表页：出现“导出 Excel”选项（状态：CONFIRMED）
  - 验证：打开导出菜单查看（类型：人工）

### 失败与边界

- 请求不支持的格式时：返回 400 和“不支持的导出格式”
  - 验证：调用 `GET /orders/export?format=pdf`，检查状态码和错误信息（类型：自动）
- 筛选结果为空时：文件只有表头
  - 验证：用空筛选结果调用 Excel 导出器（类型：自动）

## 8. 风险、回滚与待确认项

- 风险与保护措施：
  - 依赖不可用时停止验收
- 回滚方式：回退本次提交
- 待确认项：无
