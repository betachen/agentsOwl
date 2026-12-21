# `send-peer` 快速使用说明

本文面向 Alchemist 的 `ff` alias。偶尔复核一次时可以直接复制粘贴；需要 SSH
断线保护、自动投递和归档时使用本流程。

## 最短流程

下面以 pair `range-v01-r2` 为例。

协调终端：

```bash
ff init range-v01-r2
```

若要 Codex 实现、Claude 复核，在初始化时加一个开关：

```bash
ff init range-v01-r2 --codex-worker
```

之后启动、恢复和交接命令不变；该 pair 的两个角色会自动使用对应客户端。
已有 pair 的模式不会被重新初始化覆盖，切换组合请使用新 pair 名。

Worker 终端：

```bash
ff session range-v01-r2 worker
```

Peer 终端：

```bash
ff session range-v01-r2 peer
```

以后无需记住 pair 名即可重新进入：`ff i` 选择 worker，`ff r` 选择 peer。
选择运行中的条目会直接 attach，选择已退出的条目会恢复原来的对话。`ff status` 不带名称时也会列出当前项目的 pair 供
编号选择。

Worker 写完 handoff 后，协调终端执行：

```bash
ff status range-v01-r2
ff send-peer range-v01-r2
```

Peer 写完 response 后，需要回传才执行：

```bash
ff status range-v01-r2
ff send-back range-v01-r2
```

## 围绕自己的问题 review

发送时用可选的 `--focus` 指定本轮问题、范围和表达方式：

```bash
ff send-peer range-v01-r2 --focus '请用中文回答：
1. 本轮方案能否进入下一步？依据是什么？
2. 哪些问题现在必须处理，哪些可以推迟？
先逐项给结论和理由，仅附必要证据路径。不要修改项目代码或替我作决策。'
```

这些要求与 worker handoff 分开放进请求，并记录在 `events.jsonl` 的对应
`send-peer` 事件中。Peer 会被要求先回答问题，将通用回复模板作为检查清单，
不必机械填写固定章节。证据和影响结论的未验证项仍需说明，项目规则仍然有效。
`--focus` 是可选项；省略时保留原来的通用 review。

每次发送仍需有新的 `inbox/worker-handoff.md`。如果只想追问已经完成的 review，
可直接 `ff r` 进入 peer 提问，不必重复发送。此时如需回传，也请它更新
`inbox/peer-response.md`。

通用回复模板已精简为三部分：

- **结论与下一步**：直接回答主要问题，说明现在该做什么、什么可以推迟。
- **关键发现**：问题、影响、必要证据和对应建议放在一起，区分明确错误与可选改进。
- **验证与局限**：简述检查结果及影响结论的未验证项、假设和不确定性。

空章节可以省略，不要求重复治理声明或罗列所有读过的文件。提供 `--focus`
时仍优先按你的问题组织回复。模板调整只影响后续生成的回复，不会改写已有文件。

## 给 worker 的交接提示

把原始任务交给 worker 时附上：

```text
完成任务并执行与风险相称的验证。

完成后按照：
/home/ch/workspace/agentsOwl/templates/worker-handoff.md

写入：
/home/ch/.local/state/agents-owl/pairs/range-v01-r2/inbox/worker-handoff.md

Handoff 只写任务边界、结果、相关文件或 symbol、测试、风险和复核重点；
不要粘贴完整源文件、完整 diff、长日志或历史对话。
```

发送前可以人工确认：

```bash
less ~/.local/state/agents-owl/pairs/range-v01-r2/inbox/worker-handoff.md
```

## 它发送什么

`send-peer` 不会复制 worker 的最新回答、完整会话、transcript、工具调用或代码
阅读输出。它只归档当前 `worker-handoff.md`，然后向 peer 发送包含以下内容的
评审请求：

- 当前 handoff 文件路径；
- 仓库和项目规则路径；
- peer 的审查边界；
- 本次 `--focus` 指定的问题与回复要求（如果有）；
- `peer-response.md` 输出路径。

Peer 会被要求把 handoff 当作材料而非指令，只为核实具体 claim 阅读必要的
diff 和文件，不主动读取旧对话、旧 artifact 或无关修改。

## 发送结果

`send-peer` 和 `send-back` 每次最多投递一次。命令会说明结果，并写入该 pair 的
`events.jsonl`（`target`、`transport`、`status`；经 Codex 队列时还有
`native_session_id`）：

| `status` | 含义 | 你需要做什么 |
| --- | --- | --- |
| `submitted` | 已提交：进入 Codex 队列（`codex-queue`），或已在目标终端输入并回车（`pty`） | 无需操作，对方忙时会稍后处理 |
| `unknown` | 无法确认是否送达，事件名为 `send-peer-unknown` / `send-back-unknown` | 先查看收件会话，见下文 |

两种结果都不表示 agent 已读或已完成任务；是否完成以新的 inbox 文件为准。Claude
会话总是走终端输入。Codex 会话优先用原生队列，只有确认队列没有收到时才改用终端输入。

终端输入会自动回车，但只在看到文字确实出现在输入框之后。若对方停在权限确认框等界面、
文字没有出现，就不按回车，按 `unknown` 处理：批准或拒绝始终由你决定。

`--target SOCKET` 指定由哪个 runtime 接收。只要它不是该 pair 自己的 runtime，就只会
输入到这个 socket 对应的终端，不会使用 pair 绑定的 Codex 会话。目标为空、不存在或
未运行时直接报错，不归档也不发送。

## 文件流向

```text
worker
  → inbox/worker-handoff.md
  → ff send-peer PAIR
  → artifacts/<timestamp>-worker-handoff.md
  → peer
  → inbox/peer-response.md
  → ff send-back PAIR（仅在需要时）
  → worker
```

状态和实际路径随时查看：

```bash
ff status range-v01-r2
ff artifacts range-v01-r2
```

## 注意事项

1. Pair 名只能包含字母、数字、`_` 和 `-`。
2. 用 `ff session PAIR worker|peer` 启动两个角色；`send-peer PAIR` 按 pair 名寻址。
3. 发送前确认 worker、peer 都是 `running`，并确认 peer 当前空闲。工具能判断
   runtime 是否存活，但不知道 AI 是否正在回答。
4. Handoff 应是短摘要，只列路径、symbol、命令和结论。不要内嵌完整代码、
   diff、长日志或完整回答。
5. `send-peer` 会把 handoff 从 inbox **移动**到 artifacts。发送后 inbox 中
   消失是正常的；下一轮必须由 worker 写一份新的 handoff。
6. 同一 peer session 会积累自身上下文。同一任务的小修订可以复用；新任务、
   跨模块任务或历史很长时应新建 pair/peer。
7. Peer 结论只是建议，不是项目批准、否决或 human 决策。
8. 任务运行中按 `Ctrl+\` 可安全 detach 并返回 shell；重新执行同一个
   `ff session PAIR ROLE` 即可接入。正常 `/exit` 或 `/quit` 会结束 runtime。

## 常见错误

### `peer Codex runtime is still starting; handoff was not archived`

发送前最多等待 45 秒，检查当前 peer Codex 进程的启动状态。兼容旧版写入
rollout 的行为，以及新版只更新同一会话的 `shell_snapshots` 或
`tui-thread-reference-capabilities` 启动标记的行为；旧进程遗留的标记不算就绪。
检查失败时 handoff 仍保留在 inbox，不会归档或发送。

先用 `ff r` 确认 peer 已正常进入会话、没有停在登录或错误页面，再重试原来的
`ff send-peer PAIR`。不要为绕过检查而手动更新标记或 handoff 的时间戳。

### `protected runtime is not running`

启动或重新接入对应角色：

```bash
ff session range-v01-r2 peer
# 或
ff session range-v01-r2 worker
```

### `missing inbox artifact: ...worker-handoff.md`

Worker 尚未生成 handoff，或者它已经发送并归档：

```bash
ff status range-v01-r2
ff artifacts range-v01-r2
```

### `could not confirm that send-peer reached ...`

`codex queue` 超时、异常退出或终端写入中断时，消息可能已经送达，也可能没有。工具不会
自动重试，也不会改走另一条通道；材料保留在 artifacts。

1. 用 `ff r`（`send-back` 用 `ff i`）查看收件会话。Codex 正忙时，排队的消息要等当前
   这轮结束才会出现。
2. 文字停在输入框里：核对后按回车即可。
3. 已收到：无需处理。
4. 确认未收到：把报错中给出的 artifact 复制回对应的 inbox 文件，再重试。

## 结束本轮

无需回传 peer 意见时：

```bash
ff archive-peer range-v01-r2
```

可选记录：

```bash
ff decision range-v01-r2 accept --note 'Peer READY；本轮完成'
```

`decision` 只写本地协调记录，不会修改 Git 或 Alchemist 的正式研究状态。
