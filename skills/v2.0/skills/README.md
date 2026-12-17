# Issue 技能包 v2.0

这套技能把一个 Multica Issue 从需求整理推进到代码实现、审查和验收。每个环节的产出都以“评论 + 附件”的形式发布在 Issue 上，下一个环节从 Issue 附件中读取上一环节的产出。同一套技能既可以在本地仓库中运行，也可以由 Multica 拉起的 Agent 在线上运行。

## 技能

| 技能 | 负责内容 | 产出 |
| --- | --- | --- |
| `issue-loop` | 总入口。读取上下文，判断下一步，每轮最多调用一个技能 | 本轮结果说明 |
| `issue-read` | 读取 Issue 详情、完整评论、活动、必要附件和项目仓库资源 | Issue 上下文（不发布） |
| `issue-plan` | 调研代码、设计方案、向用户确认关键决策、评分 | `plan.v<n>.md`、总结评论、`清晰度` `复杂度` `可验证性` 三个字段 |
| `issue-tdd` | 按已确认计划实现，用红绿循环写代码层测试，提交并 push | commit、`impl.v<n>.md`、总结评论 |
| `issue-review` | 审查本 Issue 的 diff，分计划、缺陷、规范三个方向报告 | `review.v<n>.md`、总结评论 |
| `issue-verify` | 在运行环境中执行计划里类型为 `自动` 的验收项 | `verify.v<n>.md`、总结评论、`验收结论` 字段 |

三个验证层次互不替代：

- **代码层**（`issue-tdd`）：单元测试证明代码满足计划，并运行计划“开发验证”中的命令。
- **审查层**（`issue-review`）：阅读 diff，找测试证明不了的问题，不运行代码。
- **功能层**（`issue-verify`）：通过真实接口、命令或页面验证功能。只验收 `自动` 项，`人工` 和 `未知` 项留给人处理。

## 使用方式

从总入口开始，提供唯一的 Issue 标识：

```text
处理 Issue HTW-2152，先读取上下文并判断下一步。
```

之后按需要说明下一步：

```text
为 Issue HTW-2152 整理并发布实施计划。
按已确认计划继续实现 Issue HTW-2152。
请审查 Issue HTW-2152 的实现。
修复 Issue HTW-2152 review.v1.md 中的 D1。
请验收 Issue HTW-2152。
```

审查和验收都要用户明确提出。已有实现结果时，只说“继续”不会自动开始审查或验收。

## 流程

```mermaid
flowchart TD
    U[用户提供 Issue 标识] --> L{issue-loop<br/>判断下一步}
    L -->|没有上下文或已过期| R[issue-read<br/>读取上下文]
    R --> L
    L -->|需要计划或需求变化| P[issue-plan<br/>调研、确认、发布 plan.v&lt;n&gt;.md]
    P --> L
    L -->|计划已确认，要求实现| T[issue-tdd<br/>实现、commit、push<br/>发布 impl.v&lt;n&gt;.md]
    T --> L
    L -->|明确要求审查| V1[issue-review<br/>审查 起点..Commit<br/>发布 review.v&lt;n&gt;.md]
    L -->|明确要求验收| V2[issue-verify<br/>验收自动项<br/>发布 verify.v&lt;n&gt;.md]
    V1 -->|要求修复缺陷、规范、漏实现、错实现| T
    V1 -->|超出范围：补进计划| P
    V2 -->|不通过，反馈指向实现| T
    V2 -->|反馈改变需求| P
```

每轮只调用一个技能，调用完成后本轮结束，由下一轮重新判断。审查和验收互不依赖，可以按任意顺序进行。建议在新会话中审查，不让写代码的会话审查自己的代码。

## 产出和衔接

```mermaid
flowchart LR
    plan[plan.v&lt;k&gt;.md] -->|计划| impl[impl.v&lt;n&gt;.md<br/>远端 / 分支 / 起点 / Commit]
    impl -->|计划字段指向 plan| review[review.v&lt;m&gt;.md]
    impl -->|计划字段指向 plan| verify[verify.v&lt;m&gt;.md]
```

| 产出 | 总结评论标题 | 下游如何使用 |
| --- | --- | --- |
| `plan.v<n>.md` | `## Issue Plan：plan.v<n>.md` | `issue-tdd` 取版本最大的计划做准入和实现 |
| `impl.v<n>.md` | `## Issue TDD：impl.v<n>.md` | `issue-review` 和 `issue-verify` 从中取远端、分支、起点、Commit，再按 `计划` 字段找到对应计划；`issue-tdd` 下一轮从评论中取上一轮的起点和 Commit |
| `review.v<n>.md` | `## Issue Review：review.v<n>.md` | 用户要求修复时，`issue-tdd` 按编号修复 |
| `verify.v<n>.md` | `## Issue Verify：verify.v<n>.md` | 结论同步到 Issue 的 `验收结论` 字段 |

版本号按附件中已有的最大版本加 1。所有产出文件都只作为评论附件保存，技能运行结束时删除本地临时文件。

## Git

### 原则

技能不建分支，也不切换分支。分支由使用者或运行环境事先准备：

| | 本地 | Multica 线上 |
| --- | --- | --- |
| 谁准备分支 | 用户自己切好，例如 `1202` | Agent 运行 `multica repo checkout <url>` 时，环境从项目资源配置的 ref 新建 `agent/<agent名>/<task-id>` |
| 仓库位置 | 当前目录 | 当前目录下以仓库名命名的子目录，例如 `workdir/multica/` |
| 技能做什么 | 在当前分支上实现、commit、push | 相同 |

### 定位目标仓库

`issue-tdd`、`issue-review`、`issue-verify` 用同一条规则：

1. 当前目录是 Git 仓库时，就用当前目录；
2. 否则用当前目录下以仓库名命名的子目录。仓库名取项目仓库资源中仓库 URL 的最后一段，去掉末尾的 `.git`，例如 `.../infrastructure/multica.git` 对应 `./multica/`；
3. 两者都不是 Git 仓库时，停止并报告。

### 各技能的 Git 操作

| 技能 | 读操作 | 写操作 |
| --- | --- | --- |
| `issue-tdd` | `git status --porcelain`、`git merge-base --is-ancestor`、`git rev-parse`、`git branch --show-current`、`git remote get-url origin` | 只有 `git add <本次改动的文件>`、`git commit -m "<issue_no>: <计划标题>"`、`git push origin HEAD`，不 force push |
| `issue-review` | `git fetch <remote> <分支>`、`git merge-base --is-ancestor`、`git diff <起点>..<commit>`、`git show <commit>:<path>` | 无，不检出代码 |
| `issue-verify` 本地启动模式 | `git fetch <远端> <分支>`、`git status --porcelain` | `git checkout <commit>` 切到实现 Commit，结束后切回原来的分支或 Commit；不 stash、不 `--force` |
| `issue-verify` 访问地址模式 | 无 | 无 |

### 已有改动

`issue-tdd` 开始前用 `git status --porcelain` 记下已有改动，例如你为自己的工作流程修改、但不提交的 `AGENTS.md` 或 `.gitignore`。

- 这些文件不影响运行，也不会被提交。
- 实现需要修改其中某个文件时，技能停止并报告，因为没法把你的改动和本次改动分开提交。

个人的忽略规则可以写在 `.git/info/exclude`，这个文件只对本地仓库生效、不会被提交，`.gitignore` 就不会一直显示为已修改。

### 起点和审查范围

`issue-tdd` 把本 Issue 的改动从哪个 commit 之后开始记为 `起点`，写入实现文件：

- 最新一条 Issue TDD 总结评论的 `Commit` 是当前 HEAD 的祖先时，是同一 Issue 的下一轮，起点沿用那条评论的 `起点`；
- 否则起点取当前 HEAD。

`issue-review` 审查 `git diff <起点>..<Commit>`。这样一个分支上先后做多个 Issue 时，后做的 Issue 不会把前面 Issue 的改动算进来：

```text
develop:  o
           \
1202:       A1---B1
```

| 审查对象 | 起点 | 范围 |
| --- | --- | --- |
| A | A1 的父提交 | A1 |
| B | A1 | B1 |

### 一个完整的本地例子

在 `1202` 上实现 HTW-2152：

```bash
git switch 1202                       # 你自己切分支，技能不做这一步
# 运行 issue-tdd
#   记下已有改动；起点取当前 HEAD，例如 a1b2c3d
#   实现并提交：HTW-2152: <计划标题>，得到 3f9c2ab
#   git push origin HEAD
#   impl.v1.md：分支 1202，起点 a1b2c3d，Commit 3f9c2ab
# 运行 issue-review：审查 git diff a1b2c3d..3f9c2ab
# 运行 issue-verify：切到 3f9c2ab 验收，结束后切回 1202
```

## 不支持或需要注意的场景

### 分支和多轮

- **线上多轮修改可能接不上上一轮。** 下面任一情况，后一轮任务都会从基准分支新建分支，看不到上一轮还没合并的 commit：上一轮已全部 push 且检出干净后又运行了 `multica repo checkout`；后一轮由另一个 Agent 执行；上一轮的工作目录已被清理或换了机器。技能不处理这个问题，这时需要先把上一轮合并，或人工处理分支。
- **本地交错做多个 Issue 时，审查范围会混入其他 Issue。** 分支上是 A1、B1、A2 时，审查 A 的第二轮，范围是 A1 到 A2，B1 也在其中，会被报告为超出范围，需要人工剔除。分支上你自己的 commit 夹在本 Issue 各轮之间时也一样。
- **验收版本包含同一分支上的其他代码。** `issue-verify` 验收的是实现 Commit 本身，同一分支上更早的其他 Issue 和你自己的提交都在其中。只验收计划里的自动项，所以不会误报，但其他代码的问题可能让验收失败。
- **多人在不同分支做同一个 Issue。** 上一轮的 Commit 不在当前分支历史中，起点退回当前 HEAD，审查只看到这一轮的改动。
- **技能不检查当前分支是不是基准分支。** 在 `develop` 或 `main` 上直接运行，会提交并 push 到这个分支。运行前确认分支。

### 远端和 push

- **`issue-tdd` 固定使用名为 `origin` 的 remote。** 仓库有多个 remote，并且目标仓库不叫 `origin` 时，push 和实现文件的 `远端` 都会出错。`issue-review` 和 `issue-verify` 按 URL 匹配 remote，不受影响。
- **push 失败不重试。** 远端分支被别人推进、没有权限或网络失败时，结论写 `未完成：push 失败`，不 pull、不 force push。线上运行环境有没有 push 凭据，取决于运行机器的配置，未经验证。
- **技能不创建 MR 或 PR。** 线上环境说明里的 `gh pr create` 只适用于 GitHub，GitLab 仓库需要人工建 MR。

### 工作区

- **已有改动的文件不能被实现修改。** 这时 `issue-tdd` 停止，需要先提交、挪开或放弃这些改动。
- **本地的未提交改动会参与测试。** `issue-tdd` 的测试跑在“当前代码 + 你的未提交改动”上，`issue-verify` 本地模式也会带上这些改动，并在验收文件中列出，版本注明“含未提交改动”。只有文档或配置类改动时没有影响，改动了代码时，两边的结果可能和纯实现 Commit 不同。
- **`issue-verify` 本地模式会切到 detached HEAD。** 验收期间工作区停在实现 Commit 上；你的未提交改动和实现 Commit 冲突时切换失败，结论写“未完成”。
- **只支持一个仓库。** 定位规则只认当前目录或以仓库名命名的子目录。一个 Issue 涉及多个仓库、仓库目录名和 URL 最后一段不一致时，技能停止。
- **线上必须先检出。** Agent 没有运行 `multica repo checkout` 时，工作目录下没有仓库，`issue-tdd`、`issue-review` 和 `issue-verify` 本地模式都会停止。
- **项目资源是本地目录时未验证。** `local_directory` 资源的 `in_place` 模式和本地使用相同；`worktree` 模式下运行环境会在任务结束时自动提交遗留改动，和本技能包的提交方式是否冲突未经验证。

### 检查和格式

- **开发验证没有基线对比。** 计划“开发验证”中的命令失败一律记为 `failed`，结论写“未完成”，技能不判断失败是否在改动前就已存在。
- **旧格式的实现文件不能审查和验收。** 没有 `起点` 字段的 `impl.v<n>.md` 会被 `issue-review` 和 `issue-verify` 拒绝，需要用当前版本的 `issue-tdd` 再运行一轮。
- **`验收结论` 只覆盖自动项。** `全部通过` 不代表人工和未知项已完成，也不代表审查通过。

## 目录

```text
skills/v2.0/skills/
├── issue-loop/      总入口和路由
├── issue-read/      读取 Issue 上下文
├── issue-plan/      计划、模板、评分规则和校验脚本
├── issue-tdd/       实现、测试规则、实现文件模板和校验脚本
├── issue-review/    审查、缺陷清单、代码异味基线和校验脚本
└── issue-verify/    验收、验收文件模板和校验脚本
```

每个技能目录包含 `SKILL.md`（技能定义）、`README.md`（简介）、`agents/openai.yaml`（宿主配置）、`evals/evals.json`（评测用例），有固定产出的技能还包含 `references/`（模板和规则）和 `scripts/`（校验脚本及测试）。校验脚本的测试用 `python3 -m unittest` 在各自的 `scripts/` 目录运行。
