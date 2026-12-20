# Issue 技能包 v2.0

这套技能把一个 Multica Issue 从需求整理推进到代码实现、审查和验收。每个环节的产出都以“评论 + 附件”的形式发布在 Issue 上，下一个环节从 Issue 附件中读取上一环节的产出。`issue-plan` 需要用户参与澄清，必须有人介入，不要求在线上运行；其余技能既可以在本地仓库中运行，也可以由 Multica 拉起的 Agent 在线上运行。

## 技能

| 技能 | 负责内容 | 产出 |
| --- | --- | --- |
| `issue-loop` | 总入口。读取上下文，判断下一步 | 实现产生新 commit 后把 `验收结论` 改为 `待验收` |
| `issue-read` | 按当前任务需要读取 Issue 详情、评论、活动、必要附件和项目仓库资源 | 将 Issue 上下文加载到当前 Agent（不发布） |
| `issue-plan` | 调研代码、设计方案、向用户确认关键决策、评分 | `plan.v<n>.md`、总结评论、`清晰度` `复杂度` `可验证性` 三个字段 |
| `issue-tdd` | 按已发布计划实现，用红绿循环写代码层测试，提交并 push | commit、`impl.v<n>.md`、总结评论、Issue 状态 |
| `issue-review` | 审查本 Issue 的 diff，分计划、缺陷、规范三个方向报告 | `review.v<n>.md`、总结评论、Issue 状态（有阻塞问题时） |
| `issue-verify` | 在运行环境中执行计划里类型为 `自动` 的验收项 | `verify.v<n>.md`、总结评论、`验收结论` 字段、Issue 状态（不通过时） |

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
按已发布计划继续实现 Issue HTW-2152。
请审查 Issue HTW-2152 的实现。
修复 Issue HTW-2152 review.v1.md 中的 #3。
请验收 Issue HTW-2152。
```

审查、验收和返工由模型结合当前上下文与用户意图判断。

## 流程

```mermaid
flowchart TD
    U[用户提供 Issue 标识] --> L{issue-loop<br/>判断下一步}
    L -->|没有上下文或已过期| R[issue-read<br/>读取上下文]
    R --> L
    L -->|需要计划或需求变化| P[issue-plan<br/>调研、确认、发布 plan.v&lt;n&gt;.md]
    P --> L
    L -->|已有计划，要求实现| T[issue-tdd<br/>实现、commit、push<br/>发布 impl.v&lt;n&gt;.md]
    T --> L
    L -->|需要审查| V1[issue-review<br/>审查本 Issue 的 commit<br/>发布 review.v&lt;n&gt;.md]
    L -->|需要验收| V2[issue-verify<br/>验收自动项<br/>发布 verify.v&lt;n&gt;.md]
    V1 -->|要求修复缺陷、规范、漏实现、错实现| T
    V1 -->|超出范围：补进计划| P
    V2 -->|不通过，反馈指向实现| T
    V2 -->|反馈改变需求| P
```

先审查、后验收。审查结论为 `有阻塞问题` 时，先回到 `issue-tdd` 修复，代码不再变动后再验收，避免验收结果被后续修复作废。验收之后又有新 commit 时，需要重新审查和验收。

## 产出和衔接

```mermaid
flowchart LR
    plan[plan.v&lt;k&gt;.md] -->|计划| impl[impl.v&lt;n&gt;.md<br/>远端 / 分支 / Commit]
    impl -->|计划字段指向 plan| review[review.v&lt;m&gt;.md]
    impl -->|计划字段指向 plan| verify[verify.v&lt;m&gt;.md]
```

| 产出 | 总结评论标题 | 下游如何使用 |
| --- | --- | --- |
| `plan.v<n>.md` | `## Issue Plan：plan.v<n>.md` | `issue-tdd` 取版本最大的计划做准入和实现 |
| `impl.v<n>.md` | `## Issue TDD：impl.v<n>.md` | `issue-review` 和 `issue-verify` 从中取分支和 Commit，再按 `计划` 字段找到对应计划 |
| `review.v<n>.md` | `## Issue Review：review.v<n>.md` | 用户要求修复时，`issue-tdd` 按编号修复 |
| `verify.v<n>.md` | `## Issue Verify：verify.v<n>.md` | 结论同步到 Issue 的 `验收结论` 字段，字段只表示当前代码的验收状态，历史看总结评论 |

版本号在发布前用 `multica issue comment list` 实时读取附件，取已有的最大版本加 1，不使用 Issue 上下文中的附件清单。所有产出文件都只作为评论附件保存，技能运行结束时删除本地临时文件。

## Issue 状态

`issue-tdd`、`issue-review`、`issue-verify` 在收尾时调整 Issue 状态，其他技能不改状态。所有状态变更都用 `multica issue status <issue_no> <key> --no-start`，不触发 Agent 运行；脚本在评论发布成功后才改状态，并用 `multica issue get` 读回核对。

| 技能 | 时机 | 状态 |
| --- | --- | --- |
| `issue-tdd` | 判断可以进入实现后 | `in_progress` |
| `issue-tdd` | 结论为 `全部通过` | `in_review` |
| `issue-tdd` | 结论为 `未完成`（含 push 失败） | `in_progress` |
| `issue-review` | 结论为 `有阻塞问题` | `started_2`（返工） |
| `issue-verify` | 结论为 `不通过` | `started_2`（返工） |

未进入实现、未开始审查、审查无阻塞问题、验收全部通过、未完成或无自动验收项时，状态不变。验收只覆盖自动项，技能不把 Issue 改为 `done`，完成由人确认后设置。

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
| `issue-tdd` | `git status --porcelain`；`finish.py` 读取分支、HEAD 和远端地址 | 由 `finish.py` 执行：`git add <本次改动的文件>`、`git commit -m "<issue_no>: <计划标题>"`；结论为全部通过时 `git push origin HEAD`，不 force push |
| `issue-review` | `git fetch origin <分支>`、`git log --grep "^<issue_no>: " <Commit>`、`git show` | 无，不检出代码 |
| `issue-verify` 本地启动模式 | `git fetch <远端> <分支>`，`<远端>` 是实现文件记录的 URL | `git worktree add --detach <operation-dir>/app <Commit>` 在操作目录检出实现 Commit，验收结束后由 `finish.py` 执行 `git worktree remove`；不切换用户的工作区 |
| `issue-verify` 访问地址模式 | 无 | 无 |

### 已有改动

`issue-tdd` 在判断能否实现时用 `git status --porcelain` 记下已有改动，例如你为自己的工作流程修改、但不提交的 `AGENTS.md` 或 `.gitignore`。

- 这些文件不影响运行，也不会被提交。
- 按计划判断要修改其中某个文件时，不进入实现，发布 `## Issue TDD：未进入实现` 评论列出冲突文件，状态不变，因为没法把你的改动和本次改动分开提交。
- 实现中途才发现要修改其中某个文件时，技能停止并报告，不发评论；这时 Issue 已是 `in_progress`，需要人工调整。

个人的忽略规则可以写在 `.git/info/exclude`，这个文件只对本地仓库生效、不会被提交，`.gitignore` 就不会一直显示为已修改。

### 审查范围

`issue-tdd` 提交时，commit message 固定为 `<issue_no>: <计划标题>`。`issue-review` 在实现 Commit 的历史中按 Issue 编号找出本 Issue 的全部 commit，只审查这些 commit 的改动：

```text
develop:  o ── X ── Y ── A1
                          \
1218:                      Z ── B1 ── A3
```

A1、A3 是 HTW-2152 的两轮实现，X、Y、Z 是其他人的提交，B1 是 HTW-2153。审查 HTW-2152 时，范围是 A1 和 A3；X、Y、Z、B1 都不在范围内。同一文件被多轮修改时，以实现 Commit 的最终代码为准。

### 一个完整的本地例子

在 `1202` 上实现 HTW-2152：

```bash
git switch 1202                       # 你自己切分支，技能不做这一步
# 运行 issue-tdd
#   记下已有改动
#   实现并提交：HTW-2152: <计划标题>，得到 3f9c2ab
#   git push origin HEAD
#   impl.v1.md：分支 1202，Commit 3f9c2ab
# 运行 issue-review：git log --grep "^HTW-2152: " 3f9c2ab，审查找到的 commit
# 运行 issue-verify：把 3f9c2ab 检出到操作目录的 worktree 中验收，结束后移除，1202 的工作区不变
```

## 不支持或需要注意的场景

### 运行环境

- **`issue-plan` 必须有人介入。** 有待澄清的问题时，`issue-plan` 输出问题澄清，等用户回答；所有问题澄清后才写计划文件并发布评论。计划由用户参与整理并发布，线上 Agent 再基于已发布的计划实现、审查和验收。线上运行时，`issue-loop` 不调用 `issue-plan`。

### 分支和多轮

- **线上多轮修改可能接不上上一轮。** 下面任一情况，后一轮任务都会从基准分支新建分支，看不到上一轮还没合并的 commit：上一轮已全部 push 且检出干净后又运行了 `multica repo checkout`；后一轮由另一个 Agent 执行；上一轮的工作目录已被清理或换了机器。技能不处理这个问题，这时需要先把上一轮合并，或人工处理分支。
- **不是 `issue-tdd` 提交的 commit 不会被审查。** 人工补的 commit 如果 message 不以 `<issue_no>: ` 开头，`issue-review` 找不到它。上一轮用 squash 合并且 message 被改写时，那一轮也找不到，只会少审已经合入的部分。
- **验收版本包含同一分支上的其他代码。** `issue-verify` 验收的是实现 Commit 本身，同一分支上更早的其他 Issue 和你自己的提交都在其中。只验收计划里的自动项，所以不会误报，但其他代码的问题可能让验收失败。
- **技能不检查当前分支是不是基准分支。** 在 `develop` 或 `main` 上直接运行，会提交并 push 到这个分支。运行前确认分支。

### Issue 上下文

- **版本号不受上下文过期影响。** 各技能发布前用 `multica issue comment list` 实时读取附件确定版本号，不会和已发布的版本重复。
- **各技能的输入来自 Issue 上下文。** `issue-tdd` 选取的计划和审查文件、`issue-review` 和 `issue-verify` 选取的实现文件和计划，以及 `issue-plan` 依据的上一版计划，都取自 Issue 上下文。其他会话发布的产出或新增的评论不会被自动发现，这时需要在指令中要求重新读取 Issue，例如“重新读取 HTW-2152，然后继续实现”。线上 Agent 每次被唤起时由平台加载上下文，不受影响。

### 远端和 push

- **`issue-tdd` 固定使用名为 `origin` 的 remote。** `issue-review` 同样从 `origin` 拉取。仓库有多个 remote，并且目标仓库不叫 `origin` 时，两者都会出错。`issue-verify` 直接按实现文件记录的远端 URL 拉取，不受影响。线上运行时，`multica repo checkout` 会把检出目录的 `origin` 设为项目资源的仓库 URL。
- **结论为未完成时不 push。** `issue-tdd` 只在本地提交，实现文件照常发布，说明完成到哪一步、卡在哪里。`issue-review` 和 `issue-verify` 不接手结论为未完成的实现，需要先由 `issue-tdd` 完成实现。
- **push 失败不重试。** 远端分支被别人推进、没有权限或网络失败时，结论写 `未完成：push 失败`，不 pull、不 force push。线上运行环境有没有 push 凭据，取决于运行机器的配置，未经验证。
- **技能不创建 MR 或 PR。** 线上环境说明里的 `gh pr create` 只适用于 GitHub，GitLab 仓库需要人工建 MR。

### 工作区

- **已有改动的文件不能被实现修改。** `issue-tdd` 不进入实现并发布说明评论，需要先提交、挪开或放弃这些改动。
- **本地的未提交改动会参与测试。** `issue-tdd` 的测试跑在“当前代码 + 你的未提交改动”上。只有文档或配置类改动时没有影响，改动了代码时，结果可能和纯实现 Commit 不同。`issue-verify` 在单独的 worktree 中验收实现 Commit 本身，不包含这些改动。
- **`issue-verify` 本地模式需要重新准备依赖和配置。** worktree 中没有 `node_modules`、`.env` 这类不进 Git 的文件，依赖要重新安装，本地配置由 Agent 按仓库文档准备，并写在验收文件的环境准备中。会话中断留下的 worktree，下次验收开始时由 `git worktree prune` 清掉失效记录。
- **只支持一个仓库。** 定位规则只认当前目录或以仓库名命名的子目录。一个 Issue 涉及多个仓库、仓库目录名和 URL 最后一段不一致时，技能停止。
- **线上必须先检出。** Agent 没有运行 `multica repo checkout` 时，工作目录下没有仓库，`issue-tdd`、`issue-review` 和 `issue-verify` 本地模式都会停止。
- **项目资源是本地目录时未验证。** `local_directory` 资源的 `in_place` 模式和本地使用相同；`worktree` 模式下运行环境会在任务结束时自动提交遗留改动，和本技能包的提交方式是否冲突未经验证。

### 检查和格式

- **开发验证没有基线对比。** 计划“开发验证”中的命令失败一律记为 `failed`，结论写“未完成”，技能不判断失败是否在改动前就已存在。
- **`验收结论` 只覆盖自动项。** `全部通过` 不代表人工和未知项已完成，也不代表审查通过。
- **`验收结论` 为 `待验收` 表示代码在上次验收后有新 commit。** 这个值由 `issue-loop` 写入，需要重新验收。
- **返工状态依赖工作区配置。** `started_2` 是当前工作区自定义的返工状态 key。其他工作区没有这个 key 时，`issue-review` 和 `issue-verify` 改状态失败，脚本以退出码 3 报告原始错误，评论已经发布。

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

每个技能目录包含 `SKILL.md`（技能定义）、`README.md`（简介）、`agents/openai.yaml`（宿主配置）、`evals/evals.json`（评测用例），有固定产出的技能还包含 `references/`（模板和规则）和 `scripts/`（校验脚本及测试）。校验脚本的测试在各自的 `scripts/` 目录用 `python3 -m unittest discover -p '*_test.py'` 运行。
