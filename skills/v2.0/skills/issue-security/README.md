# Issue Security

`issue-security` 按完整评论时间线计算并读取 `issue-tdd` 生成的最新同名同类型 `impl.md`，从中取得分支和头 Commit，计算当前 Issue 的实现 Commit 范围并执行安全专项审查。审查只覆盖这些 Commit 的 patch。

## 产出

- `security.md`：安全报告；
- Issue 总结评论；
- `安全审查结论`扩展属性，正常审查值为 `<通过|不通过|未完成>|impl.md-v<n>|security.md-v<n>`，无法开始审查时为 `未完成|impl.md-v<n>`。

默认门禁是 `HIGH`。已确认的 `HIGH` 或 `CRITICAL` 发现为 `不通过`，范围或关键检查未完成为 `未完成`，其余完整审查为 `通过`。

## 本地验证

在该目录运行：

```bash
python3 -m unittest discover -s scripts -p '*_test.py'
```
