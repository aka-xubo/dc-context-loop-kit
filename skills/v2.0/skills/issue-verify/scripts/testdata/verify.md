## 验收结果

- 计划：plan.md
- 计划附件 ID：a-plan-1
- 实现：impl.md
- 实现附件版本：impl.md-v2
- Commit：3f9c2ab
- 环境：https://orders.example.test
- 版本：3f9c2ab（部署版本由用户提供，未核对）
- 结论：通过

### 环境准备

- 无

### 验收记录

- V1：订单列表有数据时：下载 .xlsx 文件，中文正常，列与 CSV 一致
  - 预期：返回可解析的 xlsx 文件，中文单元格可读，表头与 CSV 一致
  - 实际观察：HTTP 200，响应为 xlsx，表头包含订单号和客户名，中文单元格显示正常
  - 命令或请求：`GET https://orders.example.test/orders/export?format=xlsx`
  - 结果：通过
- V3：请求不支持的格式时：返回 400 和“不支持的导出格式”
  - 预期：状态码为 400，错误信息包含“不支持的导出格式”
  - 实际观察：HTTP 400，响应正文为“不支持的导出格式”
  - 命令或请求：`GET https://orders.example.test/orders/export?format=pdf`
  - 结果：通过
- V4：筛选结果为空时：文件只有表头
  - 预期：文件可解析且只有表头行
  - 实际观察：HTTP 200，解析工作表得到 1 行，内容为表头
  - 命令或请求：`GET https://orders.example.test/orders/export?format=xlsx&filter=empty`
  - 结果：通过
