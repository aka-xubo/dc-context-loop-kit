---
name: issue-read
description: 使用 multica CLI 按当前任务需要读取 Multica/Deep Crew Issue，并将可复核的 Issue 事实加载到当前 Agent 上下文。用户提供 Issue URL、UUID、Issue Key，或要求查看、分析 Issue 时使用。
metadata:
  version: "1.0.0"
---

# Issue Read

使用 `multica CLI`，根据当前上下文自主判断需要读取哪些 Issue 信息、读取到什么深度，并从中获取 Issue Key、项目仓库资源、评论和回复时间线、附件清单、读取完整性、缺失信息和冲突，加载到当前 Agent 上下文。后续技能直接使用这些上下文信息。

按需读取 Issue 详情、评论、回复、活动、项目资源、必要附件以及承载缺失信息的关联 Issue、文档、PR 或 commit。需要完整讨论或判断历史变化时读取相关完整线程和活动记录。信息已经足够时停止，不为填充格式读取无关内容。

无法确认唯一 Issue URL、UUID 或 Issue Key 时停止读取，不猜测目标 Issue。只读 Issue 内容，不修改 Issue、评论、附件、字段或外部系统。不输出认证 token、Cookie、环境变量中的秘密或私有凭据。
