---
name: issue-security
description: 对一个 Issue 已完成的实现执行安全专项审查，按本 Issue 的精确 diff、威胁模型和项目类型检查可利用的安全风险，并发布版本化的 Markdown 报告和机器可读 JSON。用户明确要求安全审查、漏洞审查、变更安全检查或在普通代码审查之外做 security review 时使用。要求已有 Issue 上下文。
metadata:
  version: "1.0.0"
---

# Issue Security

## 目标

审查本 Issue 引入或放大的安全影响。审查对象是 `issue-tdd` 记录的实现 Commit 和该 Issue 的全部实现 Commit，不把同一分支上其他 Issue 的改动归因给当前 Issue。

每次运行产出：

1. `security.v<n>.md`，供人阅读和在 Issue 中复核；
2. `security-result.v<n>.json`，保存结构化结果、覆盖范围和证据索引；
3. 一条总结评论，列出结论、正式发现、待验证风险和覆盖状态。

安全审查是 `issue-review` 的专项层。它不重复报告计划符合度、一般缺陷、代码异味或功能验收结果。

## 第一性原理

安全结论必须同时回答五个问题：

1. **谁能做什么**：攻击者身份、权限和可控输入是什么；
2. **输入如何到达危险操作**：从入口到信任边界、数据处理和敏感资源的路径是什么；
3. **控制试图保护谁和什么**：被绕过的认证、授权、租户或资源控制是什么；
4. **影响是否可达且足够严重**：需要什么前置条件，成功后影响哪类资产；
5. **本 Issue 是否引入或放大风险**：风险必须能归因到当前 Issue 的 diff，而不是仅存在于历史代码。

写不出可复核利用路径、受影响主体或具体安全结果的信号不能成为正式发现。证据不足但值得确认的信号进入 `needs_validation`，无法在当前范围内判断时记录为覆盖缺口。

## 触发条件

以下请求使用本技能：

- 用户明确要求安全审查、漏洞审查或变更安全检查；
- 用户要求检查一个 Issue 的实现是否引入安全风险；
- 用户要求对实现 diff 做 security review；
- 用户要求在普通审查之外做安全专项审查。

## 输入和前置条件

需要已有 Issue 上下文：

- Issue Key、标题、描述、评论和已确认决策；
- 项目仓库资源；
- 最新 `impl.v<n>.md` 及其指向的 `plan.v<n>.md`；
- 实现文件中的远端、分支和 Commit。

缺少 Issue Key、仓库资源、实现文件或计划时停止并发布“未开始安全审查”的说明。实现结论以 `未完成` 开头时不审查。

## 工作区和安全边界

沿用 2.0 技能包的仓库定位和操作目录规则：

- 当前目录是 Git 仓库时使用当前目录，否则使用项目仓库资源中仓库名对应的子目录；
- 操作目录位于工作目录内，只存放下载的附件和临时报告，结束时删除；
- 不检出代码，不修改代码、测试、计划、Issue 描述或 Issue 字段；
- 只使用只读 Git 命令。静态分析默认不运行应用，不访问生产系统，不使用真实凭据，不向外部目标发送请求；
- 如果确实需要复现才能判断，记录为 `needs_validation`，由具备隔离环境和授权的后续流程处理。不得为了得到证据而放宽权限边界。

## 流程

### 1. 取得上下文

取附件中版本号最大的 `impl.v<m>.md`，再按其 `计划` 字段取得��应的计划文件。附件缺失或下载失败时停止。读取仓库中的 `AGENTS.md`、`CLAUDE.md`、`README.md` 以及计划或实现明确引用的安全规范。

### 2. 确定精确审查范围

从实现文件读取 `分支` 和 `Commit`。按 `issue-review` 的规则：

```bash
git fetch origin <分支>
git merge-base --is-ancestor <Commit> origin/<分支>
git log --format=%H --grep "^<issue_no>: " <Commit>
```

输出的 commit 是本 Issue 的全部实现范围。使用 `git show <sha>` 查看变更，用 `git show <Commit>:<path>` 查看最终文件。未提交工作区、暂存区和未跟踪文件只在报告中作为“当前工作区附加范围”记录，不能冒充已发布实现 Commit。

基线优先使用实现 Commit 的第一父提交。如果实现文件明确给出基线，记录该基线并说明来源。无法确定基线、Commit 不在远端分支上或找不到本 Issue 的 commit 时，不给出完整安全结论，使用 `--blocked` 发布说明。

### 3. 建立覆盖清单

使用 `scripts/collect_changes.py` 或等价的只读 Git 命令收集：

- 每个实现 commit 的 added、modified、deleted、renamed 文件；
- 当前工作区的 unstaged、staged 和 untracked 文件；
- 被排除的二进制、缓存、日志、构建产物和生成文件；
- 无法读取、未纳入或与当前 Issue 关联不清的文件。

默认按路径纳入所有可能影响安全的源码、配置、基础设施、依赖、策略、脚本和测试文件，不用有限后缀白名单。每个文件必须在 `coverage` 中有 `reviewed`、`not_applicable`、`excluded` 或 `unavailable` 状态和理由。存在未覆盖文件时，结论只能是“范围不完整”，不能写成完整通过。

### 4. 构建威胁模型

优先读取仓库已有的安全上下文，例如 `.security-audit/threat-model.md`、`THREAT-MODEL.md`、`.security-audit/context.md`、安全架构文档、服务边界说明和身份模型。没有时在报告中写出基于当前材料的最小模型：

- 资产和信任边界；
- 外部、租户、内部和自动化攻击者；
- 入口、可控输入、身份和权限；
- 数据流、敏感操作和现有控制；
- 需要确认的假设。

威胁模型用于决定检查范围，不把假设当作事实。部署、代理、浏览器、身份策略、云厂商设置和拓扑如果不在可见材料中，列入假设或 `needs_validation`。参考 `references/threat-model.md`。

### 5. 选择检查类别

根据改动涉及的项目类型和数据流选择类别，不机械遍历不相关清单。至少检查适用的类别：

- 身份认证、授权、租户隔离和资源所有权；
- 注入和解释器边界，包括 SQL、命令、模板、表达式、路径和 XSS；
- SSRF、文件读写、反序列化、任意代码执行和开放重定向；
- 密钥、个人数据、日志、错误信息和跨边界数据泄露；
- 会话、加密、随机数、CSRF、CORS 和安全响应头；
- 外部 URL、Webhook、依赖、插件、动态加载和 CI/CD 供应链；
- 云、部署、容器、权限、网络边界和默认配置；
- AI、LLM、RAG、Agent 工具调用和模型输出自动执行；
- 资源耗尽、限流、并发和可用性边界；
- 二进制、协议、RPC、消息和本地 IPC（项目适用时）。

每个类别在 `checks` 中记录 `reviewed`、`not_applicable` 或 `unavailable`，附带证据位置和简短结论。详细清单见 `references/attack-classes.md`。

### 6. 分析和独立复核

对每个候选风险记录：

- 攻击者和权限；
- 前置条件；
- 可控输入；
- 从入口到危险操作的数据流；
- 现有控制及其缺口；
- 位置和证据；
- 是否由当前 Issue 新增或放大；
- 利用路径、影响和修复建议。

完成初审后做一次独立只读复核。复核者从原始代码、配置、提交和仓库文档重新检查，不把初审 prose 当作证据。至少重新检查所有 `HIGH`、`MEDIUM` 和 `needs_validation` 候选，确认位置、可控性、受影响主体、影响、归因和是否存在相反证据。正式发现需要 `independent_review` 记录复核结论。复核结论优先于初审判断，无法确认的正式发现必须降为 `needs_validation` 或 `rejected`。

正式发现仅允许：

- `severity` 为 `CRITICAL`、`HIGH` 或 `MEDIUM`；
- `confidence` 为 `HIGH` 或 `MEDIUM`；
- `introduced_or_amplified` 为 `true`；
- 有可定位证据、完整利用路径、受影响主体和具体安全结果。

低影响、历史遗留、无法归因、只有模式匹配或缺少入口和影响证据的信号进入 `rejected` 或 `needs_validation`，不得升级成正式发现。

### 7. 生成和校验结果

在操作目录生成 `security-result.json`，结构遵循 `scripts/validate_security.py` 的校验规则。报告至少包含：

- 审查元数据和精确范围；
- 威胁模型；
- 变更和覆盖清单；
- 检查类别及其证据；
- `confirmed`、`needs_validation`、`rejected`；
- 结论和覆盖完整性。

运行：

```bash
python3 <skill-dir>/scripts/validate_security.py <operation-dir>/security-result.json \
  --issue <issue_no>
```

校验通过后运行 `finish.py`。校验失败时修正记录，不删除发现、不降低级别、不改写范围来绕过校验。

### 8. 发布

发布前运行：

```bash
multica issue comment list <issue_no> --full --output json
```

在所有评论附件中查找 `security.v<k>.md`，取最大版本加一，没有时从 1 开始。不要使用过期上下文中的附件清单确定版本号。

使用：

```bash
python3 <skill-dir>/scripts/finish.py <issue_no> \
  --impl <impl.v<m>.md> --plan <plan.v<k>.md> \
  --branch <分支> --commit <实现 Commit> \
  --commits <本 Issue commit...> \
  --version <n> --result <operation-dir>/security-result.json \
  --cleanup <operation-dir>
```

脚本会生成并发布 `security.v<n>.md` 和 `security-result.v<n>.json`。发布到当前 Issue 的脱敏报告属于本技能交付范围，不把报告发送到其他外部系统。发布失败时保留原始错误，不改用其他写入方式。

## 结论规则

- 存在 `CRITICAL` 或 `HIGH` 正式发现时，结论为 `有高风险发现`；
- 没有高风险但存在 `MEDIUM` 正式发现时，结论为 `有中风险发现`；
- 没有正式发现且 `scope.complete` 为 `true` 时，结论为 `未发现达到阈值的安全漏洞`；
- 没有正式发现但存在 `needs_validation` 时，结论为 `需要补充证据`；
- 没有正式发现但覆盖不完整或关键检查为 `unavailable` 时，结论为 `范围不完整，不能得出完整通过结论`；
- 存在 `needs_validation` 时，结论中必须列出待确认数量和缺失证据；
- `needs_validation` 不分配正式严重性。它表示存在源代码支持的边界假设，但决定性事实在当前材料中不可见。

## 结果

返回：

- Issue No、评论 ID和附件 ID；
- `security.v<n>.md` 和 `security-result.v<n>.json`；
- 覆盖完整性、检查类别统计；
- 正式发现、待验证风险和已驳回候选数量；
- 发布和临时文件清理结果。

## 边界

- 不修改原有 `security` 技能；
- 不修改 Issue 状态；
- 不复制密钥、令牌、个人数据或完整敏感文件；
- 不把未验证假设写成漏洞，不因没有发现就掩盖覆盖缺口。
