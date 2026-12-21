# 从 Research Gate v0 迁移

AgentsOwl 保留旧工具的断线保护、handoff、artifact 和事件日志能力，移除了
“双 AI 必须严格交叉验证并形成 gate”的治理假设。

## 概念映射

| Research Gate v0 | AgentsOwl |
|---|---|
| implementer | worker |
| reviewer / auditor | advisory peer |
| `implementer-done.md` | `worker-handoff.md` |
| `reviewer-done.md` | `peer-response.md` |
| PASS / NEEDS_REVISION / REJECT | READY / SUGGEST_CHANGES / HARD_ERROR |
| project-local `.agent-console/pairs/` | external XDG state |
| reviewer protocol as gate | repository policy as authority |

旧命令和旧角色名已移除，请改用：

```text
send-review          → send-peer
archive-implementer  → archive-worker
archive-review       → archive-peer
impl/implementer     → worker
review/reviewer      → peer
```

## 移除自定义启动命令

`session PAIR ROLE --command CMD` 以及环境变量 `AGENTS_OWL_WORKER_CMD`、
`AGENTS_OWL_PEER_CMD`、`IMPLEMENTER_CMD`、`REVIEWER_CMD` 已移除。它们能让 runtime 运行
另一个会话，而 pair 登记的仍是旧会话，`send-back` 因此可能发错对象。

- 选择客户端组合：`ff init PAIR [--codex-worker]`。
- 模型等选项：写在客户端自己的配置中。
- 独立会话：`ff solo claude|codex`，或直接运行原生客户端。

## 移除 topic 会话

按 topic 单独建立的会话与 pair 功能重叠，已移除；所有协作会话统一使用 pair。

```text
ff impl TOPIC / session new --role worker  → ff init PAIR，再 ff session PAIR worker
ff review TOPIC / session new --role peer  → ff session PAIR peer
session resume / session attach            → ff i、ff r 或 ff session PAIR ROLE
session finish/rename/inspect/archive/...  → 无对应命令
sessions --all / --json                    → 无对应选项
```

- 升级前先从 `~/.claude/settings.json` 删除调用 `agents-owl hook claude` 的
  `SessionStart`/`SessionEnd` hook，否则 Claude 每次开始或结束会话都会报错。保留
  `cleanupPeriodDays`：恢复 pair 依赖 Claude 的历史。
- 旧索引 `~/.local/state/agents-owl/sessions/` 不再读取，也不会自动删除。原生对话仍归
  provider 所有，可用 `claude --resume` 或 `codex resume` 打开。

## Shell alias 迁移

删除五个旧 alias，只保留一个指向项目的 `ff`：

```bash
alias ff='cd /path/to/project && /path/to/agentsOwl/bin/agents-owl'
```

旧行为已经迁入 AgentsOwl 参数：

```text
ff          → 全部会话列表/选择器
ff i        → worker 列表/选择器
ff r        → peer 列表/选择器
```

实际 `.bashrc` 中使用完整路径，避免 alias 执行时变量不存在。

这些入口默认进入由透明 PTY 保护的 Claude/Codex 原生 TUI。SSH 异常断开
后重新执行 `ff`，选择 `running` 会话并 attach；不需要额外启动参数。

## 旧数据

旧 `.agent-console` 数据不会自动删除。若其中有需要保留的历史，先复制到
安全位置；新任务使用 `agents-owl status PAIR` 显示的 state 路径。旧的
project-local reviewer protocol 不应复制成新项目权威规则。

旧 `pair decision` 的内容只可作为历史协调记录，不应自动迁入项目正式
decision log。
