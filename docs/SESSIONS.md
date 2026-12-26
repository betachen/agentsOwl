# 断线安全的原生会话

## 边界

AgentsOwl 只补 provider 原生 CLI 缺少的 SSH 断线保护，不替代其会话系统：

```text
terminal ⇄ dtach PTY ⇄ Claude/Codex native TUI
                         └─ provider-owned session ID + transcript
```

`dtach` master 持有 PTY。SSH 或终端异常消失时，只有前端连接断开，正在推理、
调用工具或写代码的 agent 继续运行。它不解释终端数据流，因此没有窗口、状态
栏、copy mode 或额外 UI。唯一的例外是[未查看标记](#未查看标记)，它只在前端连接一侧
工作，不涉及 `dtach` master。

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

### Codex 的 profile

首次启动 Codex 时，AgentsOwl 创建 `~/.codex/agents-owl.config.toml`，并用
`codex --profile agents-owl` 启动。只有 AgentsOwl 启动的 Codex 读取它，其他 Codex 会话和
`config.toml` 不受影响。文件包含两项设置：

- `SessionStart` hook：登记当前打开的是哪个会话。它只写 AgentsOwl 的绑定文件，不输出内容。
  Codex 会在首次启动时请你审核（“Hooks need review”）。确认命令是
  `…/bin/agents-owl codex-session`，选择信任后生效；不信任时会话照常可用，但新会话无法
  恢复和收信。AgentsOwl 不会替你信任或绕过审核。
- `thread_unload_delay_secs = 0`：离开的会话立即卸载。默认的 60 秒内，发给旧会话的
  消息会在后台执行而界面上看不到。

Codex 也会把你在这些会话里选择的模型写入该文件，所以 AgentsOwl 只创建、不覆盖。必要的
设置缺失（例如移动了 AgentsOwl 目录）时会报错；删除该文件即可重新创建，hook 需重新信任。

恢复 pair 依赖 Claude 的原生历史，而 Claude 默认会清理旧会话；
需要长期保留时，在 `~/.claude/settings.json` 中调大 `cleanupPeriodDays`（例如 3650）。

## 日常流程

如果为项目配置了 `ff` alias，最短入口是：

```bash
ff init PAIR            # 新建 pair，只需一次
ff session PAIR worker  # 启动、恢复或接入该 pair 的一个角色
ff                      # 每个 pair 一行，方向键选择，回车进入
ff i                    # 只列 worker
ff r                    # 只列 peer
```

只有两种角色组合：默认是 Claude worker / Codex peer；指定 `--codex-worker`
后是 Codex worker / Claude peer。用 `ff init PAIR --codex-worker` 一次性选择组合，
后续 `ff session PAIR worker|peer`、`ff i/r`、`send-peer/send-back` 不必重复指定。
已有 pair 的组合保持不变，切换组合请创建新 pair。

选择正在运行的会话会直接 attach；选择已退出的会话（例如用 `Ctrl+D`、`/exit`
退出后）会恢复该角色原来的 provider 原生会话，上下文保持不变：

- Claude：首次启动用 `--session-id` 固定 ID，之后用 `claude --resume <id>`；
  如果上次没有产生任何对话（无 transcript），沿用同一 ID 重新开始。
- Codex：首次启动直接运行原生 `codex`，会话的第一条消息触发 hook 登记 ID，之后执行
  `codex resume <id>`。如果没有发过消息就退出，下次仍启动新会话。

`ff r` 进入已经结束最近一轮的 Codex peer 时，会停止空闲的 Codex 子进程并用同一
rollout ID 重启；这不会创建新会话。恢复界面默认预览最近约四轮问答，确保最近一条
回复可见，同时保留完整原生上下文。需要查看全部 transcript 时仍可按 `Ctrl+T`，按
`q` 返回输入界面。若任务仍在执行，则不会重启，只 attach 到现有 runtime。
反向组合中的 Codex worker 在 `ff i` 下使用相同的 Codex 恢复逻辑；Claude peer
在 `ff r` 下按 Claude 原生会话恢复。

在 TUI 内执行 `/clear`、`/new` 或 `/resume` 会切换到另一个原生会话，绑定随之处理：

- Claude 的 transcript 会记录 `/clear` 的来源会话，恢复时自动跟到最新一个；fork 视为
  独立会话，不跟随。
- Codex 在切换后的第一条消息时触发 hook，绑定随之更新。在那之前绑定仍是旧会话：
  `send-peer`、`send-back` 和 `send` 会拒绝发送，`ff i` / `ff r` 只 attach、不重启；若此时退出，
  下次恢复的是旧会话。

AgentsOwl 启动的 Codex（pair 和 solo）都带 `--no-daemon`：

- 默认情况下 Codex 会把会话托管给共享 daemon，TUI 退出后任务仍会继续执行，AgentsOwl
  看不到也停不掉。加上 `--no-daemon` 后，会话随 TUI 一起结束。
- 会话内的后台命令和子 agent 不受影响，但它们属于 TUI 进程。因此只要还有后台命令或
  子 agent 在运行，`ff i` / `ff r` 就只 attach，不会为了重绘而重启 Codex。
- 会话已在别处打开（包括仍被 daemon 持有）时，AgentsOwl 拒绝启动，不会改经 daemon 连接。
  迁移方法：等 daemon 中的会话都空闲后执行 `codex app-server daemon stop`，再逐个恢复。
  这只约束 AgentsOwl 启动的会话，你在别处仍可照常使用 daemon。

绑定关系保存在 `pairs/<PAIR>/native-sessions.json`。需要为某个角色开启全新
对话时：

```bash
agents-owl session PAIR worker --fresh
```

运行哪个客户端、恢复哪个会话只由 pair 的登记决定，不接受自定义启动命令。模型等选项请在客户端自己的配置
（`~/.claude/settings.json`、`~/.codex/config.toml`）中设置。在 AgentsOwl 启动的 Codex 里选过
的模型存在 `~/.codex/agents-owl.config.toml`，对这些会话优先于 `config.toml`。

查看 pair 状态时名称可以省略：

```bash
ff status       # 从当前仓库的 pair 中选择
ff status NAME  # 仍支持明确指定
```

## 离开与重连

会话直接运行在受保护的原生 TUI 中。按 `Ctrl+\` 使用 `dtach` 的默认
detach 键返回当前 shell；agent 和正在运行的任务继续。`Ctrl+Z` suspend 处理
仍禁用，其他键盘输入原样交给 provider。

连接异常中断后，用 `ff` 选择 `running` 会话，或再次执行
`ff session PAIR worker|peer`，即可接回；不会启动第二个 TUI。

重新连接时，Claude 会收到 `Ctrl-L` 重绘请求。Codex 不会，因为它收到 `Ctrl-L` 会清掉屏幕上的对话，
之后的连接也看不到；尺寸变化时它会自己重画对话。随后 AgentsOwl 对两者都
短暂改变 runtime 的行数，再恢复当前终端尺寸，以刷新忽略 `Ctrl-L` 的
缓存界面（例如 Claude 详情视图）。这一过程约需 0.25 秒，可能有一次轻微
闪动；尺寸刷新不会发送键盘输入，也不会切换视图或重新启动 agent。

### 未查看标记

同时开着多个 SSH 标签时，容易分不清哪个会话已完成而你还没看过。有些终端（例如 GNOME Terminal）
不会为后台标签的响铃做任何提示，所以 `ff` 把标记写进标签标题：agent 响铃时，如果你不在那个
标签，标题前加上 🍎；切进去后恢复原标题。

```bash
ff -n      # 这一次连接不加标记；也可以写在命令前，如 ff -n i
```

- 图标是 `src/agents_owl/unseen_mark.py` 开头的 `MARK`，可直接改成别的。
- 开关和图标在连接时确定。已连接的会话按 `Ctrl+\` 离开再接回即可更换，任务不中断。
- 客户端要在完成时响铃。Claude 用返回 `terminalSequence` 的 `Stop` hook；Codex 在 `[tui]` 中设置
  `notification_method = "bel"` 和 `notification_condition = "always"`。
- 终端要支持焦点报告，并显示程序设置的标题；不支持时不会出现标记，其他功能照常。
- 断开期间的响铃不会补上。

为此 `ff` 在终端与 `dtach` 前端之间转发数据，原有内容不变，只插入标题。它出错只会断开连接，
不影响运行中的 agent。加 `-n` 时不经过这一层。

## 列表与生命周期

```bash
agents-owl sessions
agents-owl sessions --no-select
agents-owl sessions --provider codex
agents-owl sessions --role worker
agents-owl sessions --global   # 包含其他项目的 pair
```

列表以 pair 为单位，一行一个，两个角色各占一列；`--global` 另加项目目录名：

```text
  #  pair        worker           peer
  1  builder     claude running   codex  exited
  2  maintain02  claude exited    codex  exited

↑↓/number pair   ←→ worker/peer   Enter open   q quit
```

当前项目没有 pair 时，`ff`、`ff i`、`ff r` 先提示 `no pairs in 项目名; showing all projects`，再给出
`--global` 的列表，此时回车进入的是其他项目的会话。`--no-select`、pipe 和脚本仍只报告当前项目；
项目有 pair、只是被 `--provider` 筛空时，也不会改列其他项目。

选中的会话显示为反色色块，开始时停在第一行的 worker：

- `↑` / `↓` 换 pair，`←` / `→` 换 worker 或 peer，回车进入；
- 输入编号跳到该行，`p` 移到 peer，因此 `1p` 加回车进入第 1 行的 peer；
- `q`、`Ctrl+C` 或 `Ctrl+D` 退出，不进入任何会话。

列表在原位置重画，不占用全屏；窗口太矮时随选择滚动。pipe、脚本环境或 `TERM=dumb` 只输出
列表，此时用 `ff session PAIR worker|peer` 进入。`ff i` / `ff r` 只显示 worker 或 peer 一列。
`--provider` 筛掉的一侧留空，不能选中。`ff status` 使用同一张表，只选择 pair。

worker 正在运行的 pair 排在前面；只有 peer 在运行的 pair 与未运行的一样，保留原有顺序。
`ff r` 只列 peer，所以按 peer 是否运行排序。编号从 1 连续排列，选择使用本次显示的同一份
排序，编号不是固定会话 ID。

worker 正在运行时，编号、pair 名和运行中的会话加粗显示为绿色；只有 peer 在运行时，编号、
pair 名和 peer 显示为粉色；未运行的不着色。`ff r` 只列 peer，运行中的都是粉色。
重定向或管道输出不含颜色控制字符；设置 `NO_COLOR=1` 可关闭颜色，选中的
色块仍会显示。
`running` 表示 runtime 可连接，不代表 agent 此刻一定正在执行任务。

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

两家各有后台机制（Claude Code 的后台 agent、Codex 的共享 daemon），语义并不对称。
AgentsOwl 选择在两者之外提供同一层 PTY 生存语义：断线保护不依赖 provider 的后台特性，不改变原生 session 身份，也不会把 Claude/Codex 的 transcript 复制到
工具自己的数据库。

## Provider 事实来源

- [dtach manual](https://manpages.debian.org/testing/dtach/dtach.1.en.html)
- [Codex CLI reference](https://developers.openai.com/codex/cli/reference/)
- [Claude Code sessions](https://code.claude.com/docs/en/sessions)
