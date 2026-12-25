# AgentsOwl

AgentsOwl 是面向研究、独立认知与知识迭代的跨厂商 AI 协作工具。我们以 Pair
为基本研究单元，让两个 Agent 围绕同一问题独立判断，让 Human 根据证据和
关键分歧作出裁决。目标是**以最小的协作成本，获得最大的独立认知收益**。

**当前 CLI** 支持 Codex 与 Claude Code 组成固定的 Worker / Peer
配对，初始化时可选任一方担任 Worker。双方能力对等，默认由 Worker 主做、Peer 独立评估；
任一方都可以请对方研究或审查代码。还可以把一份材料发给另一个 Pair 评估。发送都走
客户端自己的消息通道。单 Agent 任务可直接用 Solo。工具用透明的 `dtach` PTY
保护原生会话，沿用 provider 的 session ID，不复制 transcript。

**长期方向** 包括多种研究分工、按需隔离上下文、跨 Pair 协作拓扑和更完整的异步
Mailbox。这些能力仍待探索，目前没有上下游登记、信件列表或自动往返。[AgentsOwl 宪法](docs/CONSTITUTION.md) 阐明了
产品方向和本项目的研发哲学。我们鼓励通过重复实现发现契约遗漏，让反例和
验证方法在实现更替后留存。

## 当前协作与会话边界

- 双 AI 是核心能力。单次任务可以跳过 peer，无需强制交叉验证。
- 项目仓库的 `AGENTS.md`、架构文档和研究规则始终拥有更高权威。
- worker / peer 是默认分工，不是等级。谁可以改项目，只看你把工作交给了谁；你说“你继续做”，
  peer 就可以接手。
- 评估方区分硬错误、项目约束违规、建议和未知，不用直觉否决研究假设。
- 主做方可以接受、推迟或有证据地拒绝可选建议；human-only 决策仍由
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
- Codex CLI 和/或 Claude Code。Codex 须支持 `--no-daemon`、`--profile` 和 `codex queue`；
  收发消息在 Codex 0.180.0 与 Claude Code 2.1.357 上实测过

工具只使用 Python 标准库。

Claude/Codex 可安装共享的 AgentsOwl skill，复用 pair 分工、交接和发送流程：
运行 `python3 scripts/install_skills.py`。用法见 [skill 安装与使用](docs/SKILLS.md)。
安装后不必自己执行发送命令，在会话里说“发给 peer 独立判断”或“把这个结论告诉 builder”即可。

## 快速开始

```bash
git clone git@github.com:betachen/agentsOwl.git ~/workspace/agentsOwl
chmod +x ~/workspace/agentsOwl/bin/agents-owl
export PATH="$HOME/workspace/agentsOwl/bin:$PATH"
sudo apt install dtach

cd /path/to/project
agents-owl init my-project            # 只需一次
agents-owl session my-project worker  # 另一个终端用 peer 启动协作方
```

首次通过 AgentsOwl 打开 Codex 时会出现 “Hooks need review”。确认命令是
`…/bin/agents-owl codex-session` 后选择信任，否则新的 Codex 会话无法恢复和收信，
原因见 [Codex 的 profile](docs/SESSIONS.md#codex-的-profile)。

恢复 pair 依赖 Claude 的原生历史，而 Claude 默认会清理旧会话。需要长期保留时，在
`~/.claude/settings.json` 中调大 `cleanupPeriodDays`（例如 3650）。

会话完成而你还没切过去看时，它的标签标题前会出现 🍎，切进去就消失，见
[未查看标记](docs/SESSIONS.md#未查看标记)。

可选的单 alias 入口：

```bash
alias ff='/path/to/agentsOwl/bin/agents-owl'

ff                 # 当前项目的全部 pair，一行一个：方向键选择，回车进入
ff i               # 只列 worker
ff r               # 只列 peer，进入时显示最近上下文
ff -n              # 同 ff，但会话完成后不在标签标题前加 🍎
ff solo claude     # 当前目录的独立 Claude；不需要 pair
ff solo codex      # 当前目录的独立 Codex
```

轻量任务直接使用 `ff solo claude` 或 `ff solo codex`。它以当前目录（不是
Git 根目录）为工作环境，不读取 `.agents-owl.json`、不注入 worker/peer
模板，也不出现在 `ff` 的会话列表中。agent 仍读取其自身的全局
设置和当前项目适用的规则；solo 不会禁用这些规则。

更多说明见 [Solo 模式](docs/SOLO.md)。

AgentsOwl 默认立即进入 Claude/Codex 原生 TUI。外层 `dtach` 没有窗口、状态栏
或终端模拟层；它在 SSH/terminal 突然消失时保住 agent，也支持按 `Ctrl+\`
主动 detach。

按 `Ctrl+\` 只退出当前连接并返回 shell，agent 和正在运行的任务继续；重新
运行 `ff`，选择带颜色的 `running` 会话即可接回。
如果在 provider 内正常退出（Claude `/exit`、Codex `/quit`），agent 进程与
保护 runtime 一起结束，原生 session 历史仍由 provider 管理；再次选择该会话会
恢复原来的对话。

## 可选 worker/peer 交接

日常操作与故障排查见 [发送交接与消息](docs/SEND_PEER.md)。

```bash
agents-owl init my-project
agents-owl session my-project worker
agents-owl i                          # 选择该 pair 的 worker
agents-owl r                          # 选择该 pair 的 peer
agents-owl status                     # 不写名称时，从当前项目的 pair 中选择
```

新 pair 若需要 Codex worker / Claude peer，先执行
`agents-owl init my-project --codex-worker`，之后仍用同一组 `session`、`i/r`、
`send-peer/send-back` 命令。现有 pair 不会因省略开关而改变组合。

Worker 把本轮问题和证据写入 `agents-owl status my-project` 显示的
`inbox/worker-handoff.md`。协调端每次选择一种发送方式，当前交接会随之归档。

```bash
agents-owl send-peer my-project                # 默认独立研究
agents-owl send-peer my-project --code-review  # 改为审查本轮代码变更
```

两种方式都可加 `--focus` 指定问题或范围。话题只对本次发送有效。Peer 的回复写入
`inbox/peer-response.md`。核对任务后，按需回传给 Worker 评价。回传不会授予修改权限。

```bash
agents-owl send-back my-project
```

`send-back` 与 `send-peer` 参数相同，也可以由 Peer 发起话题，例如接手后请 Worker 审查改动：

```bash
agents-owl send-back my-project --code-review
```

全新的 Codex 会话要先有第一条消息才能收信。此时命令报 `nothing was sent`，并给出一句可以
直接粘贴到该会话的话。

发给另一个 Pair 的 Worker，对方可以属于别的项目：

```bash
agents-owl send builder --file handoff.md
```

对方只评估并向它的用户报告，不自动回信。每次跨 Pair 发送都由你发起或明确同意。

无需 Peer 参与时可以直接归档 Worker 交接。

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
  "collaboration_note": "Feedback between worker and peer is advisory; human retains project decisions."
}
```

运行 `agents-owl init <pair>` 会校验这些文件并把它们写入 pair metadata。
配置内容变化后重新执行一次 `init` 即可刷新。

## 常用命令

```text
agents-owl sessions [--provider codex|claude] [--role worker|peer] [--global] [--no-select]
agents-owl i [--provider codex|claude] [--global] [--no-select]
agents-owl r [--provider codex|claude] [--global] [--no-select]
agents-owl solo claude|codex [--name NAME] [--fresh]
agents-owl status [PAIR]
agents-owl init PAIR [--codex-worker]
agents-owl session PAIR worker|peer [--codex-worker] [--fresh]
agents-owl send-peer PAIR [--code-review] [--focus TEXT]
agents-owl send-back PAIR [--code-review] [--focus TEXT]
agents-owl send PAIR --file FILE
agents-owl archive-worker PAIR
agents-owl archive-peer PAIR
agents-owl artifacts PAIR
agents-owl show-latest PAIR [--kind worker|peer]
agents-owl decision PAIR accept|revise|reject|fork|skip-peer [--note TEXT]
```

不写子命令的 `agents-owl` 等同于 `agents-owl sessions`；要加它的选项时必须写出 `sessions`，例如用
`agents-owl sessions --global` 查看本机所有项目的 pair。当前项目没有 pair 时，终端里的列表会自动改为显示所有项目。

全局选项必须放在子命令之前：

```bash
agents-owl --repo /path/to/project --state-home /path/to/state status my-project
```

也可以设置：

```text
AGENTS_OWL_REPO
AGENTS_OWL_STATE_HOME
AGENTS_OWL_DTACH_CMD
```

## 测试

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

常规测试使用模拟的客户端。升级 Claude 或 Codex、修改投递代码或 skill 后，再用真实客户端
核对一次；它会启动临时会话并消耗少量额度，Codex 部分需先信任上述 hook：

```bash
PYTHONPATH=src python3 tests/live_contract.py -v
```
