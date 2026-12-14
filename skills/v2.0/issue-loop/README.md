# Issue Loop

`issue-loop` 是 Issue 工作总入口。

它读取 Issue 上下文，由模型判断当前应该读取、规划、实现还是验收，并且每轮只推进一个动作。

## 技能关系

```text
issue-loop
├── issue-context-reader
├── issue-planner
└── issue-tdd
```

当前工作目录没有可调用的独立验收技能。收到明确验收请求时，入口会报告能力缺失，不会生成验收结论。

## 使用方式

```text
处理 Issue HTW-2152，先读取上下文并判断下一步。
```

```text
按已确认计划继续实现 Issue HTW-2152。
```

```text
请验收 Issue HTW-2152。
```

每轮最多调用一个技能。已有实现结果时，用户只说“继续”不会被自动解释为验收授权。
