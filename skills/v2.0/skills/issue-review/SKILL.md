---
name: issue-review
description: 审查一个 Issue 已完成的实现，找出测试证明不了的问题：与计划不符、测试没覆盖的缺陷、违反仓库规范的写法。按计划、缺陷、规范三个方向给出带依据的发现，发布为带审查文件附件的总结评论。用户要求审查某个已有实现的 Issue 时使用。要求已有 Issue 上下文。
metadata:
  version: "1.0.0"
---

# Issue Review

## 目标

审查本 Issue 的 commit，找出单元测试证明不了的问题：与计划不符的改动、测试没覆盖的缺陷、违反仓库规范的写法。计划、缺陷、规范三个方向分开报告，每条发现都有可核对的依据和编号，产出 `review.md`、总结评论和 `代码审查结论`。

审查不运行代码，不修改代码、测试、计划和 Issue 字段，不向用户提问。结论为 `有阻塞问题` 时把 Issue 状态改为 `in_progress`，其他情况不改状态。

## 输入

- **Issue 上下文**：包含 Issue Key、附件清单和项目仓库资源。下文的 `<issue_no>` 取自其中的 Issue Key；
- **实现文件**：附件中最新同名附件 `impl.md`；
- **实现附件 ID**：当前使用的 `impl.md` 附件 ID，记为 `<实现附件 ID>`；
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

## 流程

### 1. 确定审查范围

从实现文件取 `分支` 和 `Commit`，拉取并找出本 Issue 的 commit：

```bash
git fetch origin <分支>
git merge-base --is-ancestor <Commit> origin/<分支>
git log --format=%h --grep "^<issue_no>: " <Commit>
```

`git log` 列出的就是本 Issue 的全部 commit，审查对象是这些 commit 的改动，同一分支上其他 Issue 或其他人的 commit 不在范围内。用 `git show <sha>` 查看每个 commit 的改动，用 `git show <Commit>:<path>` 查看最终代码。同一文件被多轮修改时，以最终代码为准。

fetch 失败、Commit 不在 `origin/<分支>` 上，或没有找到本 Issue 的 commit 时，无法开始审查，按第 4 步的说明评论方式发布并结束。

### 2. 审查

完成计划、缺陷、规范三个方向，阅读顺序和深度由 Agent 根据改动决定。改动较大时可以先看文件列表，按入口、核心逻辑、测试的顺序阅读。同一个问题只记一次，记在最贴切的方向。某个方向在本次改动中确实没有可审查的内容时，写 `- 未审查：<原因>`，不写成 `- 无`。

**计划**：依据是计划全文，逐条对照改动。发现分三类：

- **漏实现**：计划要求的行为找不到，或只完成一部分，例如只改了接口没有改服务层，只处理了成功路径；
- **错实现**：改动位置正确，但与计划的业务规则、条件、排序或状态流转不一致；
- **超出范围**：有计划没有要求的行为、抽象或无关模块改动。

每条发现写出计划依据：`<标签或 V<k>>：<计划原文>`，标签和编号只取计划中已有的内容。验收项编号 `V<k>` 按“用户可观察结果”和“失败与边界”中验收项的出现顺序从 1 开始。不审查计划本身是否合理，不把自己推断的需求写成计划发现。

**缺陷**：依据是 `references/defect-checklist.md`。找改动引入的正确性问题，不限于计划提到的场景。每条缺陷写出触发场景：什么输入或状态下，得到什么错误结果。写不出触发场景的不报告。

**规范**：依据按优先级为：

1. 实现 Commit 中的规范文件：`AGENTS.md`、`CLAUDE.md`、`CONTRIBUTING.md`、`CODING_STANDARDS.md`、`constitution.md`、`guidelines.md`，以及这些文件引用的规范文档，用 `git show <Commit>:<path>` 读取；
2. `references/smell-baseline.md` 中的 12 种代码异味。

规范文件明确允许的写法，即使符合某种异味也不报告。违反规范文件的发现引用文件名和条款；异味发现写“可能的 <异味名>”，类型写 `代码异味`，级别不高于 P2。linter、格式化工具和类型检查已经强制的规则不报告。

### 3. 核对发现

写入审查记录前，逐条重新打开发现引用的代码位置和依据原文，确认位置正确、引用一致、影响没有夸大。核对不通过的发现删除。

### 4. 发布

发布前运行 `multica issue comment list <issue_no> --full --output json`，按完整评论时间线计算当前 `<实现附件 ID>` 对应的 `impl.md` 版本。新报告仍使用固定文件名 `review.md`，发布后重新读取完整评论时间线，计算本次附件的 `review.md` 版本。写入 `代码审查结论` 的两个版本分别是当前实现附件和本次审查报告附件的时间线版本。版本只统计未删除的 `comment` 评论中的附件，按同名同 `content_type` 分组，按 `created_at` 升序、同时间按附件 ID 字典序升序编号，不读取任何服务端版本字段。

参考 `references/review-template.md` 把审查记录写入 `<operation-dir>/review-body.md`，然后运行：

```bash
python3 <skill-dir>/scripts/finish.py <issue_no> \
  --impl impl.md --impl-attachment-id <实现附件 ID> \
  --plan plan.md --plan-attachment-id <计划附件 ID> \
  --branch <分支> --commit <Commit> \
  --commits <第 1 步找到的 commit...> \
  --body <operation-dir>/review-body.md \
  --cleanup <operation-dir>
```

脚本校验审查记录，按 P0、P1 发现得出结论，统计级别合计和方向合计，生成审查文件和总结评论并发布。正常发布后写入：

```text
通过|impl.md-v<n>|review.md-v<n>
不通过|impl.md-v<n>|review.md-v<n>
```

无法开始审查时写入：

```text
未完成|impl.md-v<n>
```

结论为 `有阻塞问题` 时，属性写入成功后用 `multica issue status <issue_no> in_progress --no-start` 把 Issue 退回 `in_progress` 并读回核对。最后删除临时文件，输出结果 JSON。校验失败时按报错修正 `review-body.md` 后重新运行，不通过删除发现或降低级别来绕过校验。

无法开始审查时，把 `--commits`、`--body` 换成 `--blocked "<原因和原始错误>"`，脚本发布标题为 `## Issue Review：未开始审查` 的说明评论，不带附件，写入 `未完成|impl.md-v<n>`，不改状态。

## 结果

返回脚本输出的结果 JSON。

## 边界

- 不运行测试，不启动应用，不做安全审查；
- 不评分，不给出“建议合并”结论，审查结论不代替验收。

## 资源

- `references/review-template.md`：审查记录的结构、发现写法和级别定义；
- `references/defect-checklist.md`：缺陷检查清单；
- `references/smell-baseline.md`：代码异味基线；
- `scripts/finish.py`：校验审查记录、生成审查文件和总结评论并发布。
