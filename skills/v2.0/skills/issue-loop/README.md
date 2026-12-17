# Issue Loop

`issue-loop` 是 Issue 工作总入口。

它读取 Issue 上下文，由模型判断当前应该读取、规划、实现还是验收，并且每轮只推进一个动作。

## 技能关系

```text
issue-loop
├── issue-read
├── issue-plan
├── issue-tdd
├── issue-review
└── issue-verify
```

收到明确审查请求时，入口调用 `issue-review`，从计划、缺陷、规范三个方向审查实现 diff。收到明确验收请求时，入口调用 `issue-verify`。它只验收计划中的自动项，人工和未知项保留给人处理。审查结论不能代替验收。

## 使用方式

```text
处理 Issue HTW-2152，先读取上下文并判断下一步。
```

```text
按已确认计划继续实现 Issue HTW-2152。
```

```text
请审查 Issue HTW-2152 的实现。
```

```text
修复 Issue HTW-2152 review.v1.md 中的 D1。
```

```text
请验收 Issue HTW-2152。
```

每轮最多调用一个技能。已有实现结果时，用户只说“继续”不会被自动解释为审查或验收授权。
