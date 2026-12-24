# Security Review Record

## 审查元数据

- issue
- repository
- branch
- base
- head
- reviewer
- reviewed_at

## 审查范围、基线和排除项

### 范围

- 本次 Issue 的目标和验收目标
- 基线 Commit 或基准分支
- 头 Commit
- 提交 diff、工作区 diff、暂存区 diff 和相关未跟踪文件

### 排除项

- 文件或目录
- 排除原因

## 代码变更清单

### 纳入审查

- `path/to/file`  
  相关性依据和安全影响面

### 排除审查

- `path/to/generated-artifact`  
  排除原因

## 安全检查类别和分析摘要

- 身份认证、授权、租户隔离和资源所有权
- 注入、SSRF、文件读写、代码执行和反序列化
- 密钥、敏感数据、日志、错误信息、会话和加密
- 外部 URL、Webhook、依赖、插件、动态加载和 CI/CD
- AI、LLM、RAG、Agent 工具调用和模型输出执行

每个类别记录检查入口、关键数据流、现有控制和结论。只把本次变更新增或放大的安全影响列为正式发现。

## 正式发现

正式发现只保留影响为 HIGH 或 MEDIUM 且证据充分的风险。每条发现使用以下字段

### SEC-001

- id `SEC-001`
- severity `HIGH` 或 `MEDIUM`
- confidence `HIGH` 或 `MEDIUM`
- category
- title
- location `path/to/file:line`
- description
- exploit_path
- impact
- recommendation

没有正式发现时，必须原样写出

> 未发现符合阈值的 HIGH 或 MEDIUM 漏洞。

## 待确认风险 `needs_review`

### REVIEW-001

- id `REVIEW-001`
- risk_signal
- missing_evidence
- confirmation_steps
- potential_impact

没有待确认风险时写 `- 无`。

## 已过滤候选

### FILTER-001

- signal
- evidence_location
- filtered_reason

没有已过滤候选时写 `- 无`。

## 审查结论和 Issue 状态建议

- 结论
- 正式发现数量
- `needs_review` 数量
- 未覆盖范围
- Issue 状态建议
