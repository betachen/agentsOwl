# 断线安全的原生会话

## 边界

AgentsOwl 只补 provider 原生 CLI 缺少的 SSH 断线保护，不替代其会话系统：

```text
terminal ⇄ dtach PTY ⇄ Claude/Codex native TUI
                         └─ provider-owned session ID + transcript
```

`dtach` master 持有 PTY。SSH 或终端异常消失时，只有前端连接断开，正在推理、
调用工具或写代码的 agent 继续运行。它不解释终端数据流，因此没有窗口、状态
栏、copy mode 或额外 UI。

AgentsOwl 索引的唯一键是 `(provider, native_session_id)`。`native_name`、
topic、role、repo、lifecycle、runtime socket 和关联会话都是外部索引字段；
transcript 始终归 Claude/Codex 所有。

索引默认写在：

```text
~/.local/state/agents-owl/sessions/index.json
```

runtime socket 默认写在：

```text
~/.local/state/agents-owl/runtimes/<hash>.sock
```

索引写操作使用进程锁，并通过同目录临时文件、`fsync` 和原子替换提交。

## 首次设置

安装透明 PTY 保护器：

```bash
sudo apt install dtach
```

如果可执行文件不叫 `dtach`，可以设置 `AGENTS_OWL_DTACH_CMD`。

Codex 无需额外配置。首次启动直接运行原生 `codex`；当该会话产生了可识别的
rollout 后，AgentsOwl 在受保护 PTY 中执行 `codex resume <native-id>`。
app-server 只用于 topic 会话元数据管理。

Claude 需要一次性安装 `SessionStart`/`SessionEnd` hooks：

```bash
agents-owl hook install-claude --retention-days 3650
```

安装命令会原子合并 `~/.claude/settings.json`，保留已有字段和 hooks，并可
重复运行。普通 Claude 会话不会进入索引；只有 AgentsOwl 设置了
`AGENTS_OWL_MANAGED_SESSION=1` 的会话才会登记 provider 原生 ID。

## 日常流程

如果为项目配置了 `ff` alias，最短入口是：

```bash
ff                 # 全部会话
ff i               # worker 列表；同时显示固定 pair，选择后进入
ff r               # peer 列表；同时显示固定 pair，选择后进入
ff impl [TOPIC]    # 新建 Claude worker
ff review [TOPIC]  # 新建 Codex peer
ff impl TOPIC --codex-worker  # 新建 Codex worker；同 topic 的 review 使用 Claude
```

只有两种角色组合：默认是 Claude worker / Codex peer；指定 `--codex-worker`
后是 Codex worker / Claude peer。`ff review TOPIC` 会从同 topic 已有会话
推断组合；如果先创建 peer，可运行 `ff review TOPIC --codex-worker`。
用于 `send-peer` 的固定 pair 则用 `ff init PAIR --codex-worker` 一次性选择组合，
后续 `ff session PAIR worker|peer`、`ff i/r`、`send-peer/send-back` 不必重复指定。
已有 pair 的组合保持不变，切换组合请创建新 pair。

这些只是 AgentsOwl 内置子命令的短入口，不是 shell 中五套独立逻辑。

`ff i` / `ff r` 会合并显示两类会话：`impl/review` 创建的 topic session，以及
`session PAIR worker|peer` 创建的固定 pair runtime。表格中的 `kind` 列用于
区分二者。选择正在运行的固定 pair 会直接 attach；选择已退出的固定 pair
（例如用 `Ctrl+D`、`/exit` 退出后）会恢复该角色原来的 provider 原生会话，
上下文保持不变：

`ff r` 进入已经结束最近一轮的 Codex peer 时，会停止空闲的 Codex 子进程并用同一
rollout ID 重启；这不会创建新会话。恢复界面默认预览最近约四轮问答，确保最近一条
回复可见，同时保留完整原生上下文。需要查看全部 transcript 时仍可按 `Ctrl+T`，按
`q` 返回输入界面。若任务仍在执行，则不会重启，只 attach 到现有 runtime。
对正在运行的 Codex，`ff r` 不会自动发送 `Ctrl+T`，因此会直接回到当前主界面。
反向组合中的 Codex worker 在 `ff i` 下使用相同的 Codex 恢复逻辑；Claude peer
在 `ff r` 下按 Claude 原生会话恢复。

- Claude：首次启动用 `--session-id` 固定 ID，之后用 `claude --resume <id>`；
  如果上次没有产生任何对话（无 transcript），沿用同一 ID 重新开始。
- Codex：首次启动直接运行原生 `codex`，让 Codex 自己创建可恢复的 rollout；之后
  使用该 rollout 的 ID 执行 `codex resume <id>`。如果刚启动后立即退出、尚未产生
  rollout，下次仍直接启动新的原生 TUI。首次启动时会记录该目录已有的 rollout；
  之后只会绑定新增且唯一的 rollout，不会按目录最新会话盲目恢复。若出现多个
  候选，命令会报错，避免把其他会话的上下文接入当前角色。

在 TUI 内执行 `/clear`、`/new` 或 `/resume` 会切换到另一个原生会话，绑定随之处理：

- Claude 的 transcript 会记录 `/clear` 的来源会话，恢复时自动跟到最新一个；fork 视为
  独立会话，不跟随。
- Codex 不记录来源。同目录若存在比绑定会话更晚有过对话、且不属于其他角色的会话，
  恢复前会列出候选，回车选最新一个并更新绑定；非交互环境保持原绑定并给出警告。
  “更晚”按最后一轮对话的时间判断，不看文件修改时间，因为单纯 resume 也会改写文件。
- 候选会话仍在执行时，`ff i` / `ff r` 只 attach，不会重启 Codex。
- `send-peer` / `send-back` 遇到这种未确认的 Codex 绑定会直接报错，不归档也不发送，
  避免把内容投递到已经离开的会话；先用 `ff i` / `ff r` 选中该 pair 确认即可。

AgentsOwl 启动的 Codex（pair、solo、topic）都带 `--no-daemon`，需要支持该参数的 Codex 版本：

- 默认情况下 Codex 会把会话托管给共享 daemon，TUI 退出后任务仍会继续执行，AgentsOwl
  看不到也停不掉。加上 `--no-daemon` 后，会话随 TUI 一起结束。
- 会话内的后台命令和子 agent 不受影响，但它们属于 TUI 进程。因此只要还有后台命令或
  子 agent 在运行，`ff i` / `ff r` 就只 attach，不会为了重绘而重启 Codex。
- 会话仍被 daemon 持有时，另行打开只会看到 “open in another app”，所以 AgentsOwl 会
  给出警告并继续通过 daemon 连接。迁移方法：等所有 Codex 会话空闲后执行
  `codex app-server daemon stop`，再逐个恢复。
- 自定义命令若已指定 `--remote` 或会话选择参数，则不追加 `--no-daemon`。

绑定关系保存在 `pairs/<PAIR>/native-sessions.json`。需要为某个角色开启全新
对话时：

```bash
agents-owl session PAIR worker --fresh
```

`--command` 或 `AGENTS_OWL_WORKER_CMD`/`AGENTS_OWL_PEER_CMD` 指定的自定义
命令（非 `claude`/`codex`，或已自带 `--resume`、`resume` 等会话选择参数）
保持原样执行，不做绑定。

查看 pair 状态时名称可以省略：

```bash
ff status       # 编号选择当前仓库的 pair
ff status NAME  # 仍支持明确指定
```

新主题新会话：

```bash
agents-owl session new \
  --provider claude \
  --role worker \
  --topic 'E-021 post-impulse scan'
```

参数缺失且当前是交互终端时会逐项询问。默认原生名称是
`<topic> [<role>]`，也可以用 `--name` 指定。

该命令直接 attach 到受保护的原生 TUI。按 `Ctrl+\` 使用 `dtach` 的默认
detach 键返回当前 shell；agent 和正在运行的任务继续。`Ctrl+Z` suspend 处理
仍禁用，其他键盘输入原样交给 provider。

连接异常中断后：

```bash
agents-owl sessions
# 选择 running 会话 → attach
```

也可以直接指定：

```bash
agents-owl session attach SESSION
```

`SESSION` 可以是完整索引键、原生 ID、唯一 ID 前缀或唯一原生名称。只有仍在
运行的进程可以 attach。重新连接时 AgentsOwl 保留原有 `Ctrl-L` 重绘请求，
并短暂改变 runtime 的行数，再恢复当前终端尺寸，以刷新忽略 `Ctrl-L` 的
缓存界面（例如 Claude 详情视图）。这一过程约需 0.25 秒，可能有一次轻微
闪动；尺寸刷新不会发送键盘输入，也不会切换视图或重新启动 agent。

如果 agent 已经正常退出，runtime socket 会自动消失，会话显示为 `exited`。
此时使用 provider 原生 ID 恢复，但仍由 AgentsOwl 重新加上断线保护：

```bash
agents-owl session resume SESSION
```

`resume` 遇到仍在运行的 runtime 时会直接 attach，不会启动第二个 TUI。

同一 topic 需要可选 peer 时使用完全相同的 topic：

```bash
agents-owl session new \
  --provider codex \
  --role peer \
  --topic 'E-021 post-impulse scan'
```

同 repo、同 topic 的原生会话自动写入彼此的 `related_session_keys`。这只是
索引关联，不引入审批或强制交叉验证。

## 列表与生命周期

```bash
agents-owl sessions
agents-owl sessions --no-select
agents-owl sessions --all
agents-owl sessions --provider codex
agents-owl sessions --role worker
agents-owl sessions --global
agents-owl sessions --json
```

交互终端中会显示编号列表并询问 action；pipe 或脚本环境只输出列表。
`ff i` / `ff r` 等会话列表会将所有 `running` 条目整行加粗显示为绿色，
所有 `running` 条目稳定置顶，其余会话沉在下面；两组内部保留原有顺序，
编号从 1 连续排列。选择使用本次显示的同一份排序，编号不是固定会话 ID。
重定向或管道输出不含颜色控制字符；设置
`NO_COLOR=1` 或 `TERM=dumb` 可关闭高亮。`running` 表示 runtime 可连接，
不代表 agent 此刻一定正在执行任务。

索引存储 `active/completed/archived/missing`。显示层把 active 细分为：

- `running`：runtime socket 可连接，agent 进程仍然存活；
- `exited`：保护 runtime 已正常结束，可以用原生 ID resume；
- `orphaned`：socket 仍存在但 master 不可连接；resume 会清理该 stale socket
  并重新启动；
- `completed`：主题任务已标记完成；
- `archived`：默认列表隐藏；
- `missing`：已知原生对象在 provider 侧不可用。

## 正常退出与完成

需要暂时离开但保留任务时按 `Ctrl+\`；重新连接后用 `session attach`。不要把
detach 与 provider 退出混淆。

正常退出仍使用 provider 自己的命令（Claude `/exit`、Codex `/quit`）。退出后
agent 进程结束，`dtach` 自动移除 runtime socket；AgentsOwl 不改变、复制或
删除原生历史。

主题完成后再标记：

```bash
agents-owl session finish SESSION --outcome '完成 E-021；测试通过'
```

如果进程仍在运行，`finish` 会拒绝操作，避免把活跃任务从列表中隐藏。它会
保存 outcome、完成时间和当前 repo 的 Git HEAD（如果存在）。

## Rename 与 archive

以下归档命令只适用于列表中 `kind=topic` 的索引会话。先在原生客户端用
`/exit` 或 `/quit` 正常退出（不是 `Ctrl+\\` detach），再归档：

```bash
agents-owl session rename SESSION '新名称'
agents-owl session archive SESSION
agents-owl session unarchive SESSION
```

`ff session archive` 不带 SESSION 时可编号选择。归档后默认列表隐藏，
`ff sessions --all` 可查看，`ff session unarchive SESSION` 可恢复；归档不是
永久删除。SESSION 是会话 ID、唯一 ID 前缀或唯一原生名称，不是列表编号。

固定 pair（`kind=pair`）目前没有隐藏/归档命令，不能用上述命令归档 pair 名。
`ff archive-worker PAIR` / `ff archive-peer PAIR` 只归档交接 Markdown，
不会隐藏会话。不要为了整理列表删除 provider 历史或运行中的 socket。

- Codex rename/archive/unarchive 调用 app-server，然后更新索引。
- Claude rename 会向仍在运行的保护 runtime 发送 `/rename`；进程未运行时，
  先 resume 后在原生 TUI 中操作。
- Claude 没有与 Codex app-server 对称的外部 archive API，因此 archive 只影响
  AgentsOwl 列表，不触碰 provider transcript。
- 运行中的 session 不能 archive。

查看 Codex provider 返回的 native metadata：

```bash
agents-owl session inspect SESSION --native
```

## 为什么不用 provider 后台命令

Claude Code 有自己的后台 agent 功能，但 Codex 没有完全对称的本地 TUI
迁移机制。AgentsOwl 选择在两者之外提供同一层 PTY 生存语义：不依赖 provider
特性，不改变原生 session 身份，也不会把 Claude/Codex 的 transcript 复制到
工具自己的数据库。

## Provider 事实来源

- [dtach manual](https://manpages.debian.org/testing/dtach/dtach.1.en.html)
- [Codex app-server](https://developers.openai.com/codex/app-server/)
- [Codex CLI reference](https://developers.openai.com/codex/cli/reference/)
- [Claude Code sessions](https://code.claude.com/docs/en/sessions)
- [Claude Code hooks](https://code.claude.com/docs/en/hooks)
