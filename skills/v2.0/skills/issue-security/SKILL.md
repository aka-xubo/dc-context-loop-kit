---
name: issue-security
description: 对一个 Issue 当前实现提交范围执行安全专项审查，按精确 diff、威胁模型和项目类型检查可利用的安全问题，发布 Markdown 报告并同步安全审查结论。用户明确要求安全审查、漏洞审查或变更安全检查时使用。要求已有 Issue 上下文。
metadata:
  version: "1.0.0"
---

# Issue Security

## 目标

只审查当前 Issue 的实现提交相对基线的变更，识别该变更新增或放大的安全问题。

每次运行产出：

- 固定文件名 `security.md`；
- Issue 总结评论；
- `安全审查结论`扩展属性，正常审查值为 `<通过|不通过|未完成>|impl.md-v<n>|security.md-v<n>`，无法开始审查时为 `未完成|impl.md-v<n>`。

## 输入

- **Issue 上下文**：包含 Issue Key、附件清单和项目仓库资源。下文的 `<issue_no>` 取自其中的 Issue Key；
- **实现文件**：附件中按完整评论时间线计算的最新同名同类型附件 `impl.md`，记录它的附件 ID和时间线版本；
- **计划**：实现文件中的 `计划附件 ID` 指向的那一个 `plan.md`。`计划` 字段必须为 `plan.md`，不能重新按最新同名附件选择。

Issue 上下文中已有这些文件时直接使用；没有时下载：

```bash
multica attachment download <attachment-id> -o <operation-dir>/attachments/<attachment-id>
```

文件保存为 `<operation-dir>/attachments/<attachment-id>/<原文件名>`。先读取 `impl.md` 的 `计划附件 ID`，只下载这个 ID 对应的计划。缺少该字段时停止，不能猜测计划版本。

以下情况停止并报告，不发布评论：缺少 Issue Key、实现文件或计划，下载失败，或实现文件的结论以 `未完成` 开头。

## 工作区

- **工作目录**：运行本技能时所在的目录，`multica` 命令和脚本在这里运行；
- **目标仓库**：工作目录是 Git 仓库时，就是工作目录；否则是工作目录下以仓库名命名的子目录，仓库名取项目仓库资源中仓库 URL 的最后一段，去掉末尾的 `.git`。两者都不是 Git 仓库时，停止并报告。下文的 Git 命令在目标仓库中运行；
- **操作目录** `<operation-dir>`：位于工作目录内，本次运行新建，存放下载的附件和审查记录，不进入 Git。

审查只读 Git 对象，不检出代码，工作区的未提交改动不影响审查。

## 安全审查约束

- 不修改代码、测试、计划、Issue 描述、Issue 状态或除 `安全审查结论` 外的 Issue 字段；
- 不复制密钥、令牌、个人数据或完整敏感文件；
- 静态分析默认不运行应用，不访问生产系统，不使用真实凭据，不向外部目标发送请求；
- 如果必须复现才能判断，记录为待确认项，由具备隔离环境和授权的后续流程处理。

## 流程

### 1. 取得上下文

按输入规则取得 `impl.md` 和 `plan.md`，并读取 Issue 上下文中的描述、评论和已确认决策。读取仓库中的 `AGENTS.md`、`CLAUDE.md`、`README.md` 以及计划或实现明确引用的安全规范。优先读取仓库提供的安全上下文，具体格式见 `references/threat-model.md`。

### 2. 确定审查范围

从实现文件取 `分支` 和 `Commit`，拉取并找出本 Issue 的 commit：

```bash
git fetch origin <分支>
git merge-base --is-ancestor <Commit> origin/<分支>
git log --format=%h --grep "^<issue_no>: " <Commit>
```

`git log` 列出的就是本 Issue 的全部 commit，审查对象是这些 commit 的改动，同一分支上其他 Issue 或其他人的 commit 不在范围内。用 `git show <sha>` 查看每个 commit 的改动，用 `git show <Commit>:<path>` 查看最终代码。同一文件被多轮修改时，以最终代码为准。

fetch 失败、Commit 不在 `origin/<分支>` 上，或没有找到本 Issue 的 commit 时，无法开始审查，使用 `--blocked` 发布未开始说明。

### 3. 建立覆盖清单

将最早一个当前 Issue commit 的第一父提交记录为报告基线。基线只用于报告上下文，不替代逐 commit patch。

使用 `scripts/collect_changes.py --commits <本 Issue commit...>` 或等价的只读 Git 命令逐个收集：

- added、modified、deleted、renamed 文件；
- 被排除的二进制、缓存、日志、构建产物和生成文件；
- 无法读取或未纳入审查的文件。

默认按路径纳入可能影响安全的源码、配置、基础设施、依赖、策略、脚本和测试文件，不使用有限后缀白名单。每个文件在 `覆盖清单` 中记录 `reviewed`、`not_applicable`、`excluded` 或 `unavailable` 状态和理由。存在未覆盖文件时，结论不能是完整通过。

### 4. 建立威胁模型

优先使用仓库已有的安全上下文。没有时按 `references/threat-model.md` 建立最小模型。无法由当前 Issue、代码或仓库文档证明的部署、身份、代理、云资源和拓扑记录为假设，并在需要时列入待确认项。

### 5. 选择检查类别

按当前 diff 涉及的项目类型和数据流选择 `references/attack-classes.md` 中的类别。每个适用类别在 `安全检查` 中记录 `reviewed`、`not_applicable` 或 `unavailable`，附证据位置和结论。

### 6. 分析和独立复核

按 `references/security-template.md` 记录正式发现和待确认项。正式发现的严重性、置信度、证据字段和门禁规则见 `references/severity-and-gate.md`。

完成初审后做一次独立只读复核。复核者从原始代码、配置、提交和仓库文档重新检查，不把初审文字当作证据。至少重新检查所有正式发现和“影响门禁判断：是”的待确认项。无法确认的正式发现降为待确认项，已排除且不需要后续动作的信号不写入最终报告。

### 7. 生成和校验结果

在操作目录准备 `security-body.md`，结构遵循 `references/security-template.md`。

```bash
python3 <skill-dir>/scripts/validate_security.py <operation-dir>/security-body.md
```

校验失败时修正记录后重试，不删除发现、不降低级别、不改写范围来绕过校验。

### 8. 发布

新报告使用固定文件名 `security.md`。先按完整评论时间线计算当前 `<实现附件 ID>` 对应的 `impl.md` 版本，发布成功后重新读取完整评论时间线，计算本次 `security.md` 的版本。写入 `安全审查结论` 的两个版本分别是当前实现附件和本次安全报告附件的时间线版本。版本只统计未删除的 `comment` 评论中的附件，按同名同 `content_type` 分组，按 `created_at` 升序、同时间按附件 ID 字典序升序编号，不读取任何服务端版本字段。

```bash
python3 <skill-dir>/scripts/finish.py <issue_no> \
  --impl impl.md --impl-attachment-id <实现附件 ID> \
  --plan plan.md --plan-attachment-id <计划附件 ID> \
  --branch <分支> --commit <实现 Commit> \
  --commits <本 Issue commit...> \
  --body <operation-dir>/security-body.md \
  --cleanup <operation-dir>
```

脚本会发布报告、同步 `安全审查结论` 并读回核对。正常审查写入 `<结论>|impl.md-v<n>|security.md-v<n>`，无法开始审查写入 `未完成|impl.md-v<n>`。无法取得附件版本或属性读回不一致时，按发布失败处理。

## 资源

- `references/attack-classes.md`：安全检查类别；
- `references/threat-model.md`：最小威胁模型；
- `references/security-template.md`：报告结构和字段；
- `references/severity-and-gate.md`：严重性、置信度和三值结论；
- `scripts/collect_changes.py`：收集 Commit 变更；
- `scripts/validate_security.py`：校验报告并计算结论；
- `scripts/finish.py`：生成报告、发布评论和同步扩展属性。
