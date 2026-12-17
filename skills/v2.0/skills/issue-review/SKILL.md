---
name: issue-review
description: 以 Issue TDD 的实现结果（可指定 impl.v<n>.md 版本）为输入，以对应计划为需求依据，审查实现文件起点到实现 commit 的 diff，按计划、缺陷、规范三个方向给出带依据的发现，生成并校验 review.v<n>.md，通过 Multica CLI 发布带审查文件附件的总结评论。用户明确要求审查某个已有实现的 Issue 时使用。
metadata:
  version: "1.0.0"
---

# Issue Review

## 目标

阅读实现文件 `起点` 到 `Commit` 的 diff，找出单元测试证明不了的问题：超出计划范围的改动、测试没覆盖的缺陷、违反仓库规范的写法。计划、缺陷、规范三个方向分开审查、分开报告，每条发现都有可核对的依据，产出固定结构的 `review.v<n>.md` 及总结评论。

本技能负责审查层。Issue TDD 用单元测试证明代码满足计划，Issue Verify 在运行环境中验收功能。审查不运行代码，审查结论不能代替验收。

## 输入

- Issue 上下文，包含 Issue Key、附件清单和项目仓库资源。`<issue_no>` 取自其中的 Issue Key；
- 目标仓库，确定方式见“工作区”；
- 用户指定的实现版本，可选，例如“审查 impl.v2.md”。

## 工作区

目标仓库按顺序取：当前工作目录是 Git 仓库时，就是当前工作目录；否则是当前工作目录下以仓库名命名的子目录，仓库名取项目仓库资源中仓库 URL 的最后一段，去掉末尾的 `.git`，例如 `https://gitlab.example.com/infrastructure/multica.git` 对应 `./multica/`。两者都不是 Git 仓库时，停止并报告。下文的 Git 命令都在目标仓库中运行，`multica` 命令在当前工作目录中运行。审查版本由实现文件中的远端、分支和 Commit 决定。

从附件中取实现文件 `impl.v<n>.md`：

- 用户指定了版本时取该版本。该版本不在附件中时停止并报告，不改用其他版本；
- 没有指定时取版本号最大的一份。

再取实现文件 `计划` 字段指向的 `plan.v<k>.md`，作为计划方向的依据。实现文件和计划文件必须同时存在，计划文件名必须与实现文件字段一致。

已下载的附件直接使用，缺少的附件下载到本次运行新建的操作目录：

```bash
multica attachment download <attachment-id> -o <operation-dir>/attachments/<attachment-id>
```

下载文件保留附件原名，后续命令传入完整文件路径 `<operation-dir>/attachments/<attachment-id>/<原文件名>`，不能传下载目录。缺少 Issue 上下文、Issue Key 或实现文件，或实现文件下载失败时，停止并报告原始错误。

拿到材料后直接开始审查。审查所需材料包括实现文件、实现文件 `计划` 字段指向的计划文件、Issue Key，以及实现文件中的远端、分支、起点和 Commit。任一材料找不到、计划文件名不一致、计划与 Issue 不一致、计划无法读取，或远端、分支、起点、Commit 无法用于定位 diff 时停止并报告缺失或原始错误，不生成审查文件，不发布评论。

实现结论、计划确认状态、待确认项和验收项类型不影响是否开始审查。计划标签和验收项直接从已获取的计划文件读取，不经过单独的准入命令。

## 确定审查范围

审查目标取自实现文件的 `远端`、`分支`、`起点` 和 `Commit`：

1. 确定 remote：用 `git remote -v` 列出 remote，按主机和仓库路径与实现文件的 `远端` 比较，兼容 HTTPS 与 SSH 形式，忽略末尾的 `.git` 和斜杠。没有唯一匹配时停止；
2. 拉取：`git fetch <remote> <分支>`；
3. 确认 commit：`git merge-base --is-ancestor <commit> <remote>/<分支>` 确认 `Commit` 在实现分支历史中，`git merge-base --is-ancestor <起点> <commit>` 确认 `起点` 是 `Commit` 的祖先。分支已经前进时，仍以实现文件的 `Commit` 为审查目标；
4. 审查范围：`git diff <起点>..<commit>`。读取文件内容用 `git show <commit>:<path>`。

`起点` 由 Issue TDD 记录，是本 Issue 的改动开始前的 commit，因此同一分支上更早的其他 Issue 不进入审查范围。同一分支上，本 Issue 的两轮实现之间如果夹着其他 Issue 的 commit，这些 commit 会落在范围内，审查时按超出范围报告。

审查不检出代码，工作区的未提交改动既不影响审查，也不会被审查到。remote 没有唯一匹配、fetch 失败、commit 不存在或不在实现分支历史中、起点不是 commit 的祖先、diff 为空时停止，不发布。

## 审查

按计划、缺陷、规范的固定顺序完成三个方向。每个方向开始前重新读取该方向的依据，发现记入对应小节，不在方向之间合并或改写发现。大型 diff 先看文件列表（`git diff --stat`），按入口、核心逻辑、测试的顺序阅读。

### 计划

依据是整份计划：第 7 节以外各小节的标签，以及第 7 节的验收项 `V<k>`。逐条对照 diff，发现分三类：

- **漏实现**：计划要求的行为在 diff 中找不到，或只完成一部分，例如只改了接口没有改服务层，只处理了成功路径；
- **错实现**：改动位置正确，但规则、条件、排序或状态流转与计划不一致；
- **超出范围**：diff 中有计划没有要求的行为、抽象或无关模块改动。

每条发现的计划依据写 `<标签或 V<k>>：<计划原文>`，标签和编号只能取已获取计划文件中的内容。不审查计划本身是否合理，不把自己推断的需求写成计划发现。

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

`--plan` 用于传入已下载的计划附件。未传入时，脚本按实现文件 `计划` 字段从实现文件所在目录查找。脚本检查计划和实现文件是否可读取、文件名和 Issue 是否一致、审查文件头部字段与实现文件是否一致、小节顺序、编号连续、级别和类型取值、计划依据引用、代码异味级别和结论一致性，并生成总结评论。校验失败时修正审查文件后重新运行，不发布未通过校验的结果。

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
- 计划版本；
- 实现版本、分支、起点和 Commit；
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
