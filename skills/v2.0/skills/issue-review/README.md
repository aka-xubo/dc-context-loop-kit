# Issue Review

`issue-review` 审查一个 Issue 已完成的实现，从计划、缺陷、规范三个方向形成审查结果并发布总结评论，同时同步 `代码审查结论`。

## 职责

- 按 commit message 中的 Issue 编号找出本 Issue 的 commit，只审查这些改动，不检出代码；
- 对照计划找出漏实现、错实现和超出范围的改动；
- 按缺陷检查清单找出带触发场景的正确性问题；
- 按仓库规范文件和代码异味基线找出规范问题；
- 用 `scripts/finish.py` 生成 `review.md` 并发布总结评论；
- 把 `代码审查结论` 写成 `通过|impl.md-v<n>|review.md-v<n>`、`不通过|impl.md-v<n>|review.md-v<n>` 或 `未完成|impl.md-v<n>`；
- 版本按完整评论时间线中同名同 `content_type` 附件的 `created_at` 和附件 ID 计算，不读取服务端版本字段；
- 结论为 `有阻塞问题` 时把 Issue 状态改为 `in_progress`。

实现文件的结论为未完成、缺少实现文件或计划时，不审查。实现 Commit 不在远端、找不到本 Issue 的 commit 时，发布标题为 `## Issue Review：未开始审查` 的说明评论。每条发现带唯一编号、级别和位置，结论由脚本按 P0、P1 发现得出。审查不运行代码，审查结论不能代替验收。

## 使用方式

```text
请审查 Issue HTW-2152 的实现。
```
