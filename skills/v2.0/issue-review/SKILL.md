---
name: issue-review
description: 以 Issue TDD 的实现结果（可指定 impl.v<n>.md 版本）为输入，以对应计划为需求依据，审查实现 commit 相对基准分支的 diff，按计划、缺陷、规范三个方向给出带依据的发现，生成并校验 review.v<n>.md，通过 Multica CLI 发布带审查文件附件的总结评论。用户明确要求审查某个已有实现的 Issue 时使用。
metadata:
  version: "1.0.0"
---

# Issue Review

## 目标

阅读实现 commit 相对基准分支的 diff，找出单元测试证明不了的问题：超出计划范围的改动、测试没覆盖的缺陷、违反仓库规范的写法。计划、缺陷、规范三个方向分开审查、分开报告，每条发现都有可核对的依据，产出固定结构的 `review.v<n>.md` 及总结评论。

本技能负责审查层。Issue TDD 用单元测试证明代码满足计划，Issue Verify 在运行环境中验收功能。审查不运行代码，审查结论不能代替验收。

## 输入

- Issue 上下文，包含 Issue Key、附件清单和项目仓库资源。`<issue_no>` 取自其中的 Issue Key；
- 目标仓库，即运行本技能时所在的 Git 仓库；
- 用户指定的实现版本，可选，例如“审查 impl.v2.md”。

从附件中取实现文件 `impl.v<n>.md`：

- 用户指定了版本时取该版本。该版本不在附件中时停止并报告，不改用其他版本；
- 没有指定时取版本号最大的一份。

再取实现文件 `计划` 字段指向的 `plan.v<k>.md`，作为计划方向的依据。计划附件不存在时不停止，只跳过计划方向。

已下载的附件直接使用，缺少的附件下载到本次运行新建的操作目录：

```bash
multica attachment download <attachment-id> -o <operation-dir>/attachments/<attachment-id>
```

下载文件保留附件原名，后续命令传入完整文件路径 `<operation-dir>/attachments/<attachment-id>/<原文件名>`，不能传下载目录。缺少 Issue 上下文、Issue Key 或实现文件，或实现文件下载失败时，停止并报告原始错误。

## 准入

运行：

```bash
python3 <skill-dir>/scripts/validate_review.py items \
  <impl.v<n>.md> --plan <plan.v<k>.md> --issue <issue_no>
```

计划附件不存在时不传 `--plan`。

脚本只检查实现文件：文件名为 `impl.v<n>.md`，头部 `计划`、`远端`、`分支`、`Commit` 已填写，`Commit` 是 7 到 40 位小写十六进制。计划的确认状态、待确认项、验收项类型、实现分支名和实现结论都不影响准入。

通过时输出 JSON，包含实现文件的远端、分支、Commit，以及计划中可引用的标签 `labels` 和验收项编号 `items`（`V<k>`）。计划不可用时 `plan` 为 `null`，`plan_error` 写原因，审查文件的计划小节写“无计划可对照：<plan_error>”，总结评论的计划方向写“未审查（无计划可对照：<plan_error>）”，缺陷和规范方向照常审查。

准入失败时停止，不生成审查文件，不发布评论。

## 确定审查范围

审查目标取自实现文件的 `远端`、`分支` 和 `Commit`：

1. 确定 remote：用 `git remote -v` 列出 remote，按主机和仓库路径与实现文件的 `远端` 比较，兼容 HTTPS 与 SSH 形式，忽略末尾的 `.git` 和斜杠。没有唯一匹配时停止；
2. 确定基准分支：项目仓库资源中有与该 remote 对应的资源时，取其 `resource_ref.ref`，规范化为短分支名，来源为“项目仓库资源”；没有时用 `git remote show <remote>` 取默认分支，来源为“远端默认分支”；
3. 拉取：`git fetch <remote> <base-ref> <分支>`；
4. 确认 commit：`git merge-base --is-ancestor <commit> <remote>/<分支>`。分支已经前进时，仍以实现文件的 `Commit` 为审查目标；
5. 审查范围：`git diff <remote>/<base-ref>...<commit>`。merge-base 用 `git merge-base <remote>/<base-ref> <commit>` 取得，写入审查文件的 `基准`。读取文件内容用 `git show <commit>:<path>`。

审查不检出代码，工作区的未提交改动既不影响审查，也不会被审查到。remote 没有唯一匹配、fetch 失败、commit 不存在或不在实现分支历史中、diff 为空时停止，不发布。

## 审查

按计划、缺陷、规范的固定顺序完成三个方向。每个方向开始前重新读取该方向的依据，发现记入对应小节，不在方向之间合并或改写发现。大型 diff 先看文件列表（`git diff --stat`），按入口、核心逻辑、测试的顺序阅读。

### 计划

依据是整份计划：第 7 节以外各小节的标签，以及第 7 节的验收项 `V<k>`。逐条对照 diff，发现分三类：

- **漏实现**：计划要求的行为在 diff 中找不到，或只完成一部分，例如只改了接口没有改服务层，只处理了成功路径；
- **错实现**：改动位置正确，但规则、条件、排序或状态流转与计划不一致；
- **超出范围**：diff 中有计划没有要求的行为、抽象或无关模块改动。

每条发现的计划依据写 `<标签或 V<k>>：<计划原文>`，标签和编号只能取准入输出的 `labels` 和 `items`。不审查计划本身是否合理，不把自己推断的需求写成计划发现。

### 缺陷

依据是 `references/defect-checklist.md`。找 diff 引入的正确性问题，不限于计划提到的场景。每条缺陷写出触发场景：什么输入或状态下，得到什么错误结果。写不出触发场景的不报告。

### 规范

依据按优先级为：

1. 实现 commit 中的规范文件：`AGENTS.md`、`CLAUDE.md`、`CONTRIBUTING.md`、`CODING_STANDARDS.md`、`constitution.md`、`guidelines.md`，以及这些文件引用的规范文档，用 `git show <commit>:<path>` 读取；
2. `references/smell-baseline.md` 中的 12 种代码异味。

规范文件明确允许的写法，即使符合某种异味也不报告。违反规范文件的发现引用文件名和条款；异味发现写“可能的 <异味名>”，级别不高于 P2。linter、格式化工具和类型检查已经强制的规则不报告。读过的规范文件列入“规范来源”。

### 核对发现

写入审查文件前，逐条重新打开发现引用的代码位置和依据原文，确认位置正确、引用一致、影响没有夸大。核对不通过的发现删除。

## 审查文件和发布

确定版本号时，查找 Issue 附件中已有的 `review.v<k>.md`，取最大版本加一，没有时使用 1。按 `references/review-template.md` 在操作目录中生成审查文件，级别按其中的定义填写。

写完后运行：

```bash
python3 <skill-dir>/scripts/validate_review.py check \
  <impl.v<n>.md> <operation-dir>/review.v<m>.md \
  --plan <plan.v<k>.md> --issue <issue_no> \
  --summary-out <operation-dir>/summary.md
```

`--plan` 与准入时一致，计划附件不存在时不传。脚本检查文件名、头部字段与实现文件是否一致、小节顺序、编号连续、级别和类型取值、计划依据引用、代码异味级别和结论一致性，并生成总结评论。校验失败时修正审查文件后重新运行，不发布未通过校验的结果。

校验通过后一次发布：

```bash
multica issue comment add <issue_no> \
  --content-file <operation-dir>/summary.md \
  --attachment <operation-dir>/review.v<m>.md \
  --output json
```

`有阻塞问题` 同样发布。发布成功以 CLI 成功结果为准，记录评论 ID 和附件 ID。

结束前删除本次生成的审查文件、总结评论、下载的附件，以及本次运行新建的操作目录。校验失败、发布失败和删除失败都报告原始错误与路径。

## 结果

返回以下信息：

- Issue No；
- 计划版本，或无计划可对照的原因；
- 实现版本、分支和 Commit；
- 基准分支、merge-base 和来源；
- 审查文件版本；
- 结论；
- 三个方向各自的发现数和最严重的一项；
- 阻塞问题列表；
- 评论 ID 和附件 ID；
- 临时文件清理结果。

## 边界

- 不修改生产代码、测试、计划、Issue 字段和状态；
- 不运行测试，不启动应用；
- 不做安全审查；
- 不评分，不给出“建议合并”结论；
- 不向用户提问，不做 P0、P1 逐条裁决；
- 不调用任何技能，包括本技能，不派生子代理；
- 审查结论不代替验收，不宣布验收通过。
