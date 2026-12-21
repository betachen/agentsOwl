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

会话身份始终是 provider 自己的原生 session ID，transcript 归 Claude/Codex 所有。
AgentsOwl 只记录 pair 的每个角色绑定哪个原生会话，默认写在：

```text
~/.local/state/agents-owl/pairs/<PAIR>/native-sessions.json
```

runtime socket 默认写在：

```text
~/.local/state/agents-owl/runtimes/<hash>.sock
```

绑定通过同目录临时文件、`fsync` 和原子替换写入。

## 首次设置

安装透明 PTY 保护器：

```bash
sudo apt install dtach
```

如果可执行文件不叫 `dtach`，可以设置 `AGENTS_OWL_DTACH_CMD`。

Codex 无需额外配置。首次启动直接运行原生 `codex`；当该会话产生了可识别的
rollout 后，AgentsOwl 在受保护 PTY 中执行 `codex resume <native-id>`。

Claude 也无需安装 hook。恢复 pair 依赖 Claude 的原生历史，而 Claude 默认会清理旧会话；
需要长期保留时，在 `~/.claude/settings.json` 中调大 `cleanupPeriodDays`（例如 3650）。

## 日常流程

如果为项目配置了 `ff` alias，最短入口是：

```bash
ff init PAIR            # 新建 pair，只需一次
ff session PAIR worker  # 启动、恢复或接入该 pair 的一个角色
ff                      # 列出全部会话，选择后进入
ff i                    # 只列 worker
ff r                    # 只列 peer
```

只有两种角色组合：默认是 Claude worker / Codex peer；指定 `--codex-worker`
后是 Codex worker / Claude peer。用 `ff init PAIR --codex-worker` 一次性选择组合，
后续 `ff session PAIR worker|peer`、`ff i/r`、`send-peer/send-back` 不必重复指定。
已有 pair 的组合保持不变，切换组合请创建新 pair。

选择正在运行的会话会直接 attach；选择已退出的会话（例如用 `Ctrl+D`、`/exit`
退出后）会恢复该角色原来的 provider 原生会话，上下文保持不变：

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

AgentsOwl 启动的 Codex（pair 和 solo）都带 `--no-daemon`，需要支持该参数的 Codex 版本：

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

## 离开与重连

会话直接运行在受保护的原生 TUI 中。按 `Ctrl+\` 使用 `dtach` 的默认
detach 键返回当前 shell；agent 和正在运行的任务继续。`Ctrl+Z` suspend 处理
仍禁用，其他键盘输入原样交给 provider。

连接异常中断后，用 `ff` 选择 `running` 会话，或再次执行
`ff session PAIR worker|peer`，即可接回；不会启动第二个 TUI。

重新连接时 AgentsOwl 保留原有 `Ctrl-L` 重绘请求，
并短暂改变 runtime 的行数，再恢复当前终端尺寸，以刷新忽略 `Ctrl-L` 的
缓存界面（例如 Claude 详情视图）。这一过程约需 0.25 秒，可能有一次轻微
闪动；尺寸刷新不会发送键盘输入，也不会切换视图或重新启动 agent。

## 列表与生命周期

```bash
agents-owl sessions
agents-owl sessions --no-select
agents-owl sessions --provider codex
agents-owl sessions --role worker
agents-owl sessions --global   # 包含其他项目的 pair
```

交互终端中会显示编号列表供选择；pipe 或脚本环境只输出列表。
`ff i` / `ff r` 等会话列表会将所有 `running` 条目整行加粗显示为绿色，
所有 `running` 条目稳定置顶，其余会话沉在下面；两组内部保留原有顺序，
编号从 1 连续排列。选择使用本次显示的同一份排序，编号不是固定会话 ID。
重定向或管道输出不含颜色控制字符；设置
`NO_COLOR=1` 或 `TERM=dumb` 可关闭高亮。`running` 表示 runtime 可连接，
不代表 agent 此刻一定正在执行任务。

状态含义：

- `running`：runtime socket 可连接，agent 进程仍然存活；
- `exited`：保护 runtime 已正常结束，选择它会恢复原来的对话；
- `orphaned`：socket 仍存在但 master 不可连接；再次选择会清理该 stale socket
  并重新启动。

## 正常退出

需要暂时离开但保留任务时按 `Ctrl+\`。不要把 detach 与 provider 退出混淆。

正常退出仍使用 provider 自己的命令（Claude `/exit`、Codex `/quit`）。退出后
agent 进程结束，`dtach` 自动移除 runtime socket；AgentsOwl 不改变、复制或
删除原生历史。

目前没有隐藏或归档 pair 的命令。`ff archive-worker PAIR` / `ff archive-peer PAIR`
只归档交接 Markdown，不会隐藏会话。不要为了整理列表删除 provider 历史或运行中的
socket。

## 为什么不用 provider 后台命令

Claude Code 有自己的后台 agent 功能，但 Codex 没有完全对称的本地 TUI
迁移机制。AgentsOwl 选择在两者之外提供同一层 PTY 生存语义：不依赖 provider
特性，不改变原生 session 身份，也不会把 Claude/Codex 的 transcript 复制到
工具自己的数据库。

## Provider 事实来源

- [dtach manual](https://manpages.debian.org/testing/dtach/dtach.1.en.html)
- [Codex CLI reference](https://developers.openai.com/codex/cli/reference/)
- [Claude Code sessions](https://code.claude.com/docs/en/sessions)
