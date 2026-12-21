# AgentsOwl

AgentsOwl 是一个 disconnect-safe 的 Codex/Claude Code 会话入口，也保留可选
的双 AI 协作工具。它用透明的 `dtach` PTY 保护正在运行的 agent，避免 SSH 或
终端异常断开杀死进程；同时直接沿用 provider 自己的 session ID，不
复制 transcript，不创建另一套会话身份。

## 原则

- 双 AI 是可选协作方式，不是强制交叉验证 gate。
- 项目仓库的 `AGENTS.md`、架构文档和研究规则始终拥有更高权威。
- peer 区分硬错误、项目约束违规、建议和未知，不用直觉否决研究假设。
- worker 可以接受、推迟或有证据地拒绝可选建议；human-only 决策仍由
  human 作出。
- runtime artifact 默认位于 `~/.local/state/agents-owl/`，不污染业务仓库。
- 所有 AgentsOwl 会话默认获得断线保护；`dtach` 只转发原始终端字节，不接管
  provider TUI，也不是会话身份。
- 正常退出完全遵循 Codex/Claude 原生语义；AgentsOwl 只处理异常断线后的
  进程存活与重新连接。

会话语义与完整命令见 [docs/SESSIONS.md](docs/SESSIONS.md)，可选双 AI 语义见
[docs/WORKFLOW.md](docs/WORKFLOW.md)，从旧 Research Gate v0 迁移见
[docs/MIGRATION.md](docs/MIGRATION.md)。

## 依赖

- Python 3.10+
- dtach 0.9+
- Codex CLI 和/或 Claude Code

工具只使用 Python 标准库。

Claude/Codex 可安装共享的 AgentsOwl skill，复用 pair 分工、交接和发送流程：
运行 `python3 scripts/install_skills.py`。用法见 [skill 安装与使用](docs/SKILLS.md)。

## 快速开始

```bash
git clone git@github.com:betachen/agentsOwl.git ~/workspace/agentsOwl
chmod +x ~/workspace/agentsOwl/bin/agents-owl
export PATH="$HOME/workspace/agentsOwl/bin:$PATH"
sudo apt install dtach

cd /path/to/project
agents-owl init my-project            # 只需一次
agents-owl session my-project worker  # 另一个终端用 peer 启动复核方
```

恢复 pair 依赖 Claude 的原生历史，而 Claude 默认会清理旧会话。需要长期保留时，在
`~/.claude/settings.json` 中调大 `cleanupPeriodDays`（例如 3650）。

可选的单 alias 入口：

```bash
alias ff='/path/to/agentsOwl/bin/agents-owl'

ff                 # 当前项目全部 pair 的会话：编号选择后进入
ff i               # 只列 worker：编号选择后进入
ff r               # 只列 peer：编号选择后进入并显示最近上下文
ff solo claude     # 当前目录的独立 Claude；不需要 pair
ff solo codex      # 当前目录的独立 Codex
```

轻量任务直接使用 `ff solo claude` 或 `ff solo codex`。它以当前目录（不是
Git 根目录）为工作环境，不读取 `.agents-owl.json`、不注入 worker/peer
模板、不自动恢复历史对话，也不出现在 `ff` 的会话列表中。agent 仍读取其自身的全局
设置和当前项目适用的规则；solo 不会禁用这些规则。

按 `Ctrl+\` 脱离后，在同一目录重复同一命令即可接回仍运行的 agent。
重新接入后若主界面没有显示旧消息，solo Codex 可按 `Ctrl+T` 打开完整 transcript，
按 `q` 返回；`ff r` 对已经完成的 peer 会自动重启同一 rollout，并在进入时显示最近约
四轮问答；完整历史仍可按 `Ctrl+T` 打开。这样只优化可见上下文，不截断原生会话历史，
也不会创建新会话。对仍在执行的 peer 则只 attach，不会打断任务。这只是显示方式，
不表示上下文丢失。
不同目录和不同 provider 相互独立。若要在同一目录并行处理另一件事，使用
`ff solo claude --name another-task`，之后用同一名称接回。正常退出 agent
后，再执行该命令会启动新对话；solo 不负责恢复已结束对话的历史。
更多说明见 [Solo 模式](docs/SOLO.md)。

AgentsOwl 默认立即进入 Claude/Codex 原生 TUI。外层 `dtach` 没有窗口、状态栏
或终端模拟层；它在 SSH/terminal 突然消失时保住 agent，也支持按 `Ctrl+\`
主动 detach。

按 `Ctrl+\` 只退出当前连接并返回 shell，agent 和正在运行的任务继续；重新
运行 `ff`，选择状态为 `running` 的会话即可接回。
如果在 provider 内正常退出（Claude `/exit`、Codex `/quit`），agent 进程与
保护 runtime 一起结束，原生 session 历史仍由 provider 管理；再次选择该会话会
恢复原来的对话。

## 可选 worker/peer 交接

日常操作与故障排查见 [`send-peer` 快速使用说明](docs/SEND_PEER.md)。

```bash
agents-owl init my-project
agents-owl session my-project worker
agents-owl i                          # 选择该 pair 的 worker
agents-owl r                          # 选择该 pair 的 peer
agents-owl status                     # 不写名称时，编号选择当前项目的 pair
```

新 pair 若需要 Codex worker / Claude peer，先执行
`agents-owl init my-project --codex-worker`，之后仍用同一组 `session`、`i/r`、
`send-peer/send-back` 命令。现有 pair 不会因省略开关而改变组合。

worker 完成后写入 `agents-owl status my-project` 显示的
`inbox/worker-handoff.md`，然后协调端执行：

```bash
agents-owl send-peer my-project
```

peer 的输出写入 `inbox/peer-response.md`。需要把建议送回 worker 时：

```bash
agents-owl send-back my-project
```

peer 不是必经步骤。无需复核时可以直接归档 worker handoff：

```bash
agents-owl archive-worker my-project
agents-owl decision my-project skip-peer --note 'Low-risk local change; project checks passed'
```

## 项目接入

项目可以在仓库根目录添加 `.agents-owl.json`：

```json
{
  "policy_files": [
    "AGENTS.md",
    "docs/ARCHITECTURE.md"
  ],
  "collaboration_note": "Peer feedback is advisory; human retains project decisions."
}
```

运行 `agents-owl init <pair>` 会校验这些文件并把它们写入 pair metadata。
配置内容变化后重新执行一次 `init` 即可刷新。

## 常用命令

```text
agents-owl [sessions] [--provider codex|claude] [--role worker|peer] [--global] [--no-select]
agents-owl i [--provider codex|claude] [--global]
agents-owl r [--provider codex|claude] [--global]
agents-owl solo claude|codex [--name NAME] [--fresh]
agents-owl status [PAIR]
agents-owl init PAIR [--codex-worker]
agents-owl session PAIR worker|peer [--codex-worker] [--fresh] [--command CMD]
agents-owl send-peer PAIR [--focus 'Review questions and requirements']
agents-owl send-back PAIR
agents-owl archive-worker PAIR
agents-owl archive-peer PAIR
agents-owl artifacts PAIR
agents-owl show-latest PAIR [--kind worker|peer]
agents-owl decision PAIR accept|revise|reject|fork|skip-peer [--note TEXT]
```

topic 会话（`impl`、`review`、`session new` 等）和旧别名（`send-review` 等）已移除，
对应的新用法见 [迁移说明](docs/MIGRATION.md)。

全局选项必须放在子命令之前：

```bash
agents-owl --repo /path/to/project --state-home /path/to/state status my-project
```

也可以设置：

```text
AGENTS_OWL_REPO
AGENTS_OWL_STATE_HOME
AGENTS_OWL_WORKER_CMD
AGENTS_OWL_PEER_CMD
AGENTS_OWL_DTACH_CMD
```

## 测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
