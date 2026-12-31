---
name: issue-verify
description: 在真实运行环境中验收一个 Issue 已完成的实现：让实现 Commit 跑起来，通过真实接口、命令或页面逐项观察计划中的自动验收项，发布带验收文件的总结评论，并同步需求验收结论扩展属性。用户要求验收某个 Issue 时使用。要求已有 Issue 上下文。
metadata:
  version: "1.0.0"
---

# Issue Verify

## 目标

让实现 Commit 真正运行起来，通过真实入口逐项观察计划中的自动验收项是否成立，留下可复核的证据，产出 `verify.md` 和总结评论，并把结论写入 Issue 的 `需求验收结论` 扩展属性。

一个验收项下任一行验证为 `自动` 时即为自动项。人工和未知项留给人处理，总结评论会列出它们的数量。

`未完成`表示验收没有形成完整结论，包括自动验收项未执行、环境启动失败，或计划没有自动验收项。

验收不修改代码、测试、计划和 `需求验收结论` 以外的 Issue 字段，不向用户提问。结论为 `不通过` 时把 Issue 状态改为 `in_progress`；其他结论不改状态，也不把 Issue 改为 `done`，完成状态由人确认后设置。

## 输入

- **Issue 上下文**：包含 Issue Key、附件清单和项目仓库资源。下文的 `<issue_no>` 取自其中的 Issue Key；
- **实现文件**：附件中最新同名附件 `impl.md`，同时记录该附件 ID，记为 `<实现附件 ID>`；
- **计划**：实现文件中的 `计划附件 ID` 指向的那一个 `plan.md`。`计划` 字段必须为 `plan.md`，不能重新按最新同名附件选择；
- **访问地址**（可选）：用户提供的被测应用地址。

Issue 上下文中已有这些文件时直接使用；没有时下载：

```bash
multica attachment download <attachment-id> -o <operation-dir>/attachments/<attachment-id>
```

文件保存为 `<operation-dir>/attachments/<attachment-id>/<原文件名>`。先读取 `impl.md` 的 `计划附件 ID`，只下载这个 ID 对应的计划。缺少该字段时停止，不能猜测计划版本。

以下情况停止并报告，不发布评论：缺少 Issue Key、实现文件或计划，下载失败，或实现文件的结论以 `未完成` 开头。

## 工作区

- **工作目录**：运行本技能时所在的目录，`multica` 命令和脚本在这里运行；
- **目标仓库**：工作目录是 Git 仓库时，就是工作目录；否则是工作目录下以仓库名命名的子目录，仓库名取项目仓库资源中仓库 URL 的最后一段，去掉末尾的 `.git`。两者都不是 Git 仓库时，停止并报告；
- **操作目录** `<operation-dir>`：位于工作目录内，本次运行新建，存放下载的附件、验收记录和证据，不进入 Git。

## 流程

### 1. 确定验收项

```bash
python3 <skill-dir>/scripts/validate_verify.py items <plan-file> <impl-file> \
  --plan-attachment-id <计划附件 ID> --issue <issue_no>
```

输出计划中的自动验收项（编号 `V<k>`），以及实现的远端、分支和 Commit。没有自动验收项时，不准备环境，直接到第 4 步。

### 2. 准备运行环境

**用户提供了访问地址**：直接使用，不检出代码，不启动本地应用。能从服务本身确认部署版本就是实现 Commit 时（例如版本接口、页面上的构建信息），在环境准备中写明确认方式，第 4 步加 `--deploy-checked`。

**没有访问地址**：在目标仓库中，把实现 Commit 检出到操作目录下单独的 worktree，不切换用户当前的工作区：

```bash
git worktree prune
git fetch <远端> <分支>
git worktree add --detach <operation-dir>/app <Commit>
```

`<远端>`、`<分支>`、`<Commit>` 取自第 1 步的输出。在 `<operation-dir>/app` 中启动应用，启动方式、依赖安装和本地配置根据仓库 README、Makefile、`package.json`、`docker-compose.yml` 等实际文件决定。`.env` 这类不进 Git 的配置需要从目标仓库复制或按文档生成时，在环境准备中写明来源。

fetch 或检出失败、应用启动不了，或者没有任何真实入口可以观察时，无法开始验收，按第 4 步的说明评论方式发布并结束。

### 3. 逐项观察

按计划的目标、预期结果和边界条件，逐个自动项选择实际检查。计划写的入口已经变化时，使用当前真实入口，并记录变化。

- 通过真实接口、命令或页面入口观察行为，不用 mock、桩或单元测试结果代替；
- 记录足以复核的预期、实际观察、命令或请求；命令输出、响应和截图保存在 `<operation-dir>/app` 以外；
- 一项失败后，互不依赖的项继续检查；
- 环境准备好了，但某一项因为数据、权限等原因无法观察时，该项结果写 `未执行（原因）`；
- 不为了通过验收而修改代码、测试、数据或计划。

### 4. 发布

验收结束后先停止本次启动的应用和服务。

发布前运行 `multica issue comment list <issue_no> --full --output json`，按完整评论时间线计算当前 `<实现附件 ID>` 对应的 `impl.md` 版本。发布带附件的评论后，重新读取完整评论时间线，计算本次 `verify.md` 的版本。版本只统计未删除的 `comment` 评论中的附件，按同名同 `content_type` 分组，按 `created_at` 升序、同时间按附件 ID 字典序升序编号，不读取 `version`、`display_version` 等字段。没有目标附件或命令失败时停止发布并报告原始错误。

参考 `references/verify-template.md` 把验收记录写入 `<operation-dir>/verify-body.md`，然后运行：

```bash
python3 <skill-dir>/scripts/finish.py <issue_no> \
  --plan plan.md --impl impl.md \
  --plan-attachment-id <计划附件 ID> \
  --impl-attachment-id <实现附件 ID> \
  --body <operation-dir>/verify-body.md \
  [--url <访问地址> [--deploy-checked]] \
  [--worktree <operation-dir>/app] \
  --cleanup <operation-dir>
```

脚本校验验收记录，按评论时间线计算实现附件版本，按逐项结果得出结论，生成验收文件和总结评论并发布。带 `verify.md` 时把 `<结论>|impl.md-v<n>|verify.md-v<n>` 写入 `需求验收结论`，无法生成报告时只写 `<结论>|impl.md-v<n>`，并读回核对。这里的两个版本分别是当前实现附件和本次验收报告附件的时间线版本。结论为 `不通过` 时再用 `multica issue status <issue_no> in_progress --no-start` 把 Issue 退回 `in_progress` 并读回核对，然后移除 worktree、删除临时文件，最后输出结果 JSON。校验失败时按报错修正 `verify-body.md` 后重新运行，不通过删除验收项或改写结果来绕过校验。

其他两种情况，去掉 `--body`、`--url`：

- **无法开始验收**：加 `--blocked "<原因和原始错误>"`。脚本发布标题为 `## Issue Verify：未开始验收` 的说明评论，不带附件，`需求验收结论` 写 `未完成|impl.md-v<n>`；
- **没有自动验收项**：不加其他参数。脚本发布标题为 `## Issue Verify：无自动验收项` 的评论，不带附件，评论结论说明计划没有自动验收项，`需求验收结论` 写 `未完成|impl.md-v<n>`。

## 结果

返回脚本输出的结果 JSON。

## 边界

- 不运行计划中的开发验证命令来代替功能验收；
- 不验收计划范围以外的功能。

## 资源

- `references/verify-template.md`：验收记录的结构和结果写法；
- `scripts/validate_verify.py`：列出计划中的自动验收项；
- `scripts/finish.py`：校验验收记录，生成验收文件和总结评论，发布并同步 `需求验收结论`。
