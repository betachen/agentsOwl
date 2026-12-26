# 从 Research Gate v0 迁移

AgentsOwl 保留旧工具的断线保护、handoff、artifact 和事件日志能力，移除了
“双 AI 必须严格交叉验证并形成 gate”的治理假设。

## 概念映射

| Research Gate v0 | AgentsOwl |
|---|---|
| implementer | worker |
| reviewer / auditor | peer |
| `implementer-done.md` | `worker-handoff.md` |
| `reviewer-done.md` | `peer-response.md` |
| PASS / NEEDS_REVISION / REJECT | READY / SUGGEST_CHANGES / HARD_ERROR |
| project-local `.agent-console/pairs/` | external XDG state |
| reviewer protocol as gate | repository policy as authority |

旧命令和旧角色名已移除，请改用：

```text
send-review          → send-peer（代码审查加 --code-review）
archive-implementer  → archive-worker
archive-review       → archive-peer
impl/implementer     → worker
review/reviewer      → peer
```

## 选择 Peer 任务

原来用 `send-peer PAIR` 请求代码审查的脚本，请改用 `send-peer PAIR --code-review`。
不带该开关时默认请求独立研究。两种方式都支持 `--focus`，沿用相同的
交接文件、归档和 `send-back` 命令。旧回复仍可回传，先按问题和范围核对任务归属。

## `send-back` 可以发起话题

`send-back` 过去只能回传 Peer 的答复，现在与 `send-peer` 参数相同，也能由 Peer 发起研究或
代码审查。原来的 `send-back PAIR` 仍可照常回传。已经加载过旧版 skill 的会话，需重新加载
才会使用新用法。

## 改用原生消息通道

`send-peer` 和 `send-back` 不再向终端输入文字，改为只用 Claude 的消息 socket 和
`codex queue`。随之有以下变化：

- `--target SOCKET` 已移除，它只能靠终端输入实现。按 Pair 名寻址即可；发给
  另一个 Pair 用新增的 `send PAIR --file FILE`，发给 solo 会话请在其中直接给出文件路径。
- 确定没有发出时，材料留在 inbox，不再需要从 artifacts 复制回来。
- Codex 会话改由 hook 登记，不再扫描目录或列出候选。**已登记的会话不受影响。** 旧版启动、
  尚未登记的 Codex 会话不会再被自动认领，可用 `codex resume` 打开。
- 升级时正在运行的 Codex 会话没有新设置，请在空闲时退出，再用 `ff` 恢复一次，并按提示
  信任 hook。Claude 会话无需重启。
- 被共享 daemon 持有的 Codex 会话不再经 daemon 接入，迁移方法见
  [会话说明](SESSIONS.md)。
- skill 的发送规则已改写。已经加载过旧版 skill 的会话，发送前请让它重新加载一次。

回退到旧版本时，已登记的会话仍可恢复；`~/.codex/agents-owl.config.toml` 不会被旧版读取，
可以删除。

## 移除自定义启动命令

`session PAIR ROLE --command CMD` 以及环境变量 `AGENTS_OWL_WORKER_CMD`、
`AGENTS_OWL_PEER_CMD`、`IMPLEMENTER_CMD`、`REVIEWER_CMD` 已移除。它们能让 runtime 运行
另一个会话，而 pair 登记的仍是旧会话，`send-back` 因此可能发错对象。

- 选择客户端组合：`ff init PAIR [--codex-worker]`。
- 模型等选项：写在客户端自己的配置中。
- 独立会话：`ff solo claude|codex`，或直接运行原生客户端。

## 移除 `AGENTS_OWL_DTACH_CMD`

`ff` 现在固定运行 `PATH` 中的 `dtach`，不再由环境变量指定。如果你的可执行文件不叫 `dtach`，
在 `PATH` 中放一个同名的符号链接即可。设置过该变量的可以删除，它不再起作用。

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

## 旧数据

旧 `.agent-console` 数据不会自动删除。若其中有需要保留的历史，先复制到
安全位置；新任务使用 `agents-owl status PAIR` 显示的 state 路径。旧的
project-local reviewer protocol 不应复制成新项目权威规则。

旧 `pair decision` 的内容只可作为历史协调记录，不应自动迁入项目正式
decision log。
