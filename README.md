# Issue 技能包 v2.0

这套技能把一个 Multica Issue 从需求整理推进到代码实现、审查和验收。每个环节的产出都以“评论 + 附件”的形式发布在 Issue 上，下一个环节从 Issue 附件中读取上一环节的产出。同一套技能既可以在本地仓库中运行，也可以由 Multica 拉起的 Agent 在线上运行。

完整说明，包括产出衔接、Git 规则和不支持的场景，见 [2.0 技能包说明](skills/v2.0/skills/README.md)。

## 快速上手

从总入口 `issue-loop` 开始，提供唯一的 Issue 标识（URL、UUID 或 Issue Key）：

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

每轮只调用一个技能，调用完成后本轮结束，由下一轮重新判断。审查和验收都要用户明确提出，只说“继续”不会自动开始。

## 技能

| 技能 | 负责内容 | 产出 |
| --- | --- | --- |
| [issue-loop](skills/v2.0/skills/issue-loop/SKILL.md) | 总入口。读取上下文，判断下一步，每轮最多调用一个技能 | 本轮结果说明 |
| [issue-read](skills/v2.0/skills/issue-read/SKILL.md) | 读取 Issue 详情、完整评论、活动、必要附件和项目仓库资源 | Issue 上下文（不发布） |
| [issue-plan](skills/v2.0/skills/issue-plan/SKILL.md) | 调研代码、设计方案、向用户确认关键决策、评分 | `plan.v<n>.md`、总结评论、`清晰度` `复杂度` `可验证性` 三个字段 |
| [issue-tdd](skills/v2.0/skills/issue-tdd/SKILL.md) | 按已确认计划实现，用红绿循环写代码层测试，提交并 push | commit、`impl.v<n>.md`、总结评论 |
| [issue-review](skills/v2.0/skills/issue-review/SKILL.md) | 审查本 Issue 的 diff，分计划、缺陷、规范三个方向报告 | `review.v<n>.md`、总结评论 |
| [security](skills/v2.0/skills/security/SKILL.md) | 审查本 Issue 变更引入或放大的安全风险 | `security.md`、总结评论 |
| [issue-verify](skills/v2.0/skills/issue-verify/SKILL.md) | 在运行环境中执行计划里类型为 `自动` 的验收项 | `verify.v<n>.md`、总结评论、`验收结论` 字段 |

三个验证层次互不替代：

- **代码层**（`issue-tdd`）：单元测试证明代码满足计划，并运行计划“开发验证”中的命令。
- **审查层**（`issue-review`）：阅读 diff，找测试证明不了的问题，不运行代码。
- **安全审查层**（`security`）：围绕具体利用路径检查高影响安全风险。
- **功能层**（`issue-verify`）：通过真实接口、命令或页面验证功能。只验收 `自动` 项，`人工` 和 `未知` 项留给人处理。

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
    L -->|明确要求安全审查| S[security<br/>审查变更安全风险<br/>发布 security.md]
    L -->|明确要求验收| V2[issue-verify<br/>验收自动项<br/>发布 verify.v&lt;n&gt;.md]
    V1 -->|要求修复缺陷、规范、漏实现、错实现| T
    V1 -->|超出范围：补进计划| P
    V2 -->|不通过，反馈指向实现| T
    V2 -->|反馈改变需求| P
```

审查和验收互不依赖，可以按任意顺序进行。建议在新会话中审查，不让写代码的会话审查自己的代码。

技能不建分支，也不切换分支。`issue-tdd` 在当前分支上提交并 push 到 `origin`，运行前先确认分支。

## 安装

2.0 技能的源码位于 `skills/v2.0/skills/`，每个技能一个目录：

```text
skills/v2.0/skills/
├── issue-loop/      总入口和路由
├── issue-read/      读取 Issue 上下文
├── issue-plan/      计划、模板、评分规则和校验脚本
├── issue-tdd/       实现、测试规则、实现文件模板和校验脚本
├── issue-review/    审查、缺陷清单、代码异味基线和校验脚本
└── issue-verify/    验收、验收文件模板和校验脚本
```

按 Agent 宿主协议选择 skills 根目录，例如 `.agents/skills/`、`.codex/skills/` 或 `.claude/skills/`，把上面六个 `issue-*` 目录直接平铺到该目录下，不增加包装层。安装副本不是源码，不提交到 Git。

技能依赖 `multica` CLI 读写 Issue，校验脚本需要 `python3`。各技能的校验脚本测试在对应的 `scripts/` 目录用 `python3 -m unittest discover -p '*_test.py'` 运行。

## 1.0 技能包

1.0 的 `dc-*` 技能保留在 `skills/` 下，不再在本文展开：

- [dc-context-loop](skills/dc-context-loop/)
- [dc-issue-intake](skills/dc-issue-intake/)
- [dc-requirement-slicing](skills/dc-requirement-slicing/)
- [dc-acceptance-design](skills/dc-acceptance-design/)
- [dc-implementation-execution](skills/dc-implementation-execution/)
- [dc-acceptance-verification](skills/dc-acceptance-verification/)
- [dc-acceptance-closure](skills/dc-acceptance-closure/)
- [dc-grilling](skills/dc-grilling/)
