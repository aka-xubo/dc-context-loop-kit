# Security Review

`security` 对一个 Issue 的实现变更执行高信噪比安全审查。它只报告具有具体利用路径、影响达到 HIGH 或 MEDIUM 且证据充分的风险。

## 产出

- `security.md` 安全审查报告
- Issue 总结评论及报告附件
- 等待人工确认时的 `needs_review` 清单

## 与其他 Issue 技能的关系

- `issue-review` 负责计划符合度、一般缺陷和代码规范
- `security` 负责变更引入或放大的安全风险
- `issue-verify` 负责按计划执行功能验收

## 本地验证

在该目录运行以下命令

```bash
python3 -m unittest discover -p '*_test.py'
```
