# Issue Loop

`issue-loop` 是 Issue 工作总入口。它确认目标 Issue，理解当前上下文和用户意图，并选择读取、规划、实现、审查或验收所需的技能。

## 技能关系

```text
issue-loop
├── issue-read
├── issue-plan
├── issue-tdd
├── issue-review
├── issue-security
└── issue-verify
```

入口只负责识别上下文和路由。各技能的准入条件、执行过程和产出由各自的技能说明负责。

## 使用方式

```text
处理 Issue HTW-2152，读取上下文并继续判断。
```

```text
按已发布计划继续实现 Issue HTW-2152。
```

```text
请审查 Issue HTW-2152 的实现。
```

```text
请验收 Issue HTW-2152。
```
