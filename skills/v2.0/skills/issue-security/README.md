# Issue Security

`issue-security` 对一个 Issue 的实现 Commit 做安全专项审查。它按精确 diff 和威胁模型检查适用的攻击类别，把结果分为已确认、待验证和已驳回，并发布版本化报告。

## 产出

- `security.v<n>.md`：人类可读的安全报告；
- `security-result.v<n>.json`：机器可读的结果、证据和覆盖记录；
- Issue 总结评论。

## 本地验证

在该目录运行：

```bash
python3 -m unittest discover -s scripts -p '*_test.py'
```
