#!/usr/bin/env python3

from __future__ import annotations

import unittest

from finish_test import BODY
from validate_security import parse_body


class ValidateSecurityTest(unittest.TestCase):
    def test_valid_markdown(self):
        review = parse_body(BODY)
        self.assertEqual(review.conclusion, "通过")
        self.assertTrue(review.complete)

    def test_incomplete_scope_requires_uncovered_file(self):
        body = BODY.replace("覆盖完整：是", "覆盖完整：否").replace(
            "#### 未覆盖文件\n- 无", "#### 未覆盖文件\n- `generated/schema.json`：unavailable，无法读取生成文件"
        ).replace(
            "### 覆盖清单\n- `src/auth.py`：reviewed，检查输入和授权",
            "### 覆盖清单\n- `src/auth.py`：reviewed，检查输入和授权\n- `generated/schema.json`：unavailable，无法读取生成文件",
        ).replace("结论：通过", "结论：未完成")
        review = parse_body(body)
        self.assertEqual(review.conclusion, "未完成")
        self.assertFalse(review.complete)

    def test_formal_finding_requires_review_and_attribution(self):
        finding = """### 正式发现
#### S1 SQL 注入
- 严重性：HIGH
- 置信度：HIGH
- 类别：输入与注入
- 位置：src/auth.py:20
- 攻击者：已认证低权限用户
- 前置条件：可以提交租户 ID
- 可控输入：request.tenant_id
- 数据流：请求进入 SQL 拼接
- 现有控制：无参数化
- 证据：src/auth.py:20
- 利用路径：提交引号扩展查询条件
- 影响：读取其他租户数据
- 归因：新增，当前 Issue 引入拼接查询
- 修复建议：使用参数化查询
- 独立复核：已确认，二次复核同一数据流
"""
        body = BODY.replace("### 正式发现\n- 无", finding).replace(
            "结论：通过", "结论：不通过"
        )
        review = parse_body(body)
        self.assertEqual(review.confirmed, {"S1": "HIGH"})
        self.assertEqual(review.conclusion, "不通过")

    def test_pending_item_has_no_severity(self):
        finding = """### 待确认项
#### S1 URL 可控性不明
- 位置：src/client.py:20
- 缺失证据：调用方是否允许外部 URL
- 确认步骤：检查配置和调用链
- 待确认影响：SSRF
- 影响门禁判断：是
"""
        body = BODY.replace("### 待确认项\n- 无", finding).replace(
            "结论：通过", "结论：未完成"
        )
        review = parse_body(body)
        self.assertEqual(review.pending, {"S1": "调用方是否允许外部 URL"})
        self.assertEqual(review.conclusion, "未完成")

    def test_non_blocking_pending_item_does_not_change_pass(self):
        finding = """### 待确认项
#### S1 URL 可控性不明
- 位置：src/client.py:20
- 缺失证据：调用方是否允许外部 URL
- 确认步骤：检查配置和调用链
- 待确认影响：低影响的外部请求
- 影响门禁判断：否
"""
        body = BODY.replace("### 待确认项\n- 无", finding)
        review = parse_body(body)
        self.assertEqual(review.conclusion, "通过")

    def test_duplicate_finding_ids_are_rejected(self):
        finding = """### 已驳回候选
#### S1 历史代码
- 位置：src/old.py:1
- 理由：变更前已存在
- 证据：旧提交
"""
        body = BODY.replace("### 已驳回候选\n- 无", finding).replace(
            "### 待确认项\n- 无",
            """### 待确认项
#### S1 同一信号
- 位置：src/a.py:1
- 缺失证据：攻击者可控性
- 确认步骤：检查调用方
- 待确认影响：SSRF
- 影响门禁判断：是
""",
        ).replace("结论：通过", "结论：未完成")
        with self.assertRaisesRegex(ValueError, "发现编号重复"):
            parse_body(body)


if __name__ == "__main__":
    unittest.main()
