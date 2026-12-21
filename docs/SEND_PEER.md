# `send-peer` 快速使用说明

下文用 `ff` 作为 `agents-owl` 的别名。发送默认请求独立研究。需要审查代码变更时，
在本次 `send-peer` 后加 `--code-review`。两种模式共用同一个 Pair 和交接文件。

## 最短流程

下面以 pair `range-v01-r2` 为例。

协调终端：

```bash
ff init range-v01-r2
```

若要 Codex 担任 Worker、Claude 担任 Peer，在初始化时加一个开关。

```bash
ff init range-v01-r2 --codex-worker
```

之后启动、恢复和交接命令不变。重新初始化不会覆盖已有的客户端组合，切换组合
请使用新 Pair 名。研究和代码审查可以在原 Pair 中随时切换。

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

Worker 写完 handoff 后，协调端可用 `ff status range-v01-r2` 查看文件路径。
按需选择下列一条命令，每次发送会归档当前交接。

```bash
ff send-peer range-v01-r2                # 独立研究
ff send-peer range-v01-r2 --code-review  # 代码审查
```

Peer 写完回复后，先确认它回答的是本轮问题。需要且获准回传时执行以下命令。

```bash
ff status range-v01-r2
ff send-back range-v01-r2
```

## 选择本轮问题

**独立研究**适合检验假说、比较方案或独立复现。可以没有代码变更。希望减少先入为主
的影响时，在交接中提供问题、必要约束和原始证据，暂不附上 Worker 的结论。
模板不会隐藏已写入的内容，也不会清空 Peer 原有上下文。

```bash
ff send-peer range-v01-r2 --focus '队列超时后能确定消息未收到吗？什么证据能区分几种可能？'
```

**代码审查**适合检查指定版本或工作区的变更。交接中写清预期行为、比较基准、
相关文件和已做的验证。Peer 核对实际差异、调用方和测试，按影响报告可定位的问题、
触发条件及后果。范围不清时说明缺口，未发现实质问题时简述检查范围和局限。

```bash
ff send-peer range-v01-r2 --code-review --focus '检查这次重试逻辑是否会重复投递，给出文件位置和触发条件。'
```

以上是不同交接的一组示例。两种模式都可省略 `--focus`。提供时，Peer 优先按顺序
回答指定问题，按要求组织回复。`--focus` 与交接材料分开传递，不切换模式、不扩大
权限。下一次不带 `--code-review` 就恢复独立研究。

## 确认回复归属

发送模板要求 Peer 在回复中注明原问题，复制 `In reply to` 行中的模式和交接归档文件名。
同一 Pair 每个角色各有一个 inbox 文件。若已有另一轮待处理的回复，先处理或归档，
避免覆盖。只需追问同一问题时，可以直接用 `ff r` 进入 Peer 会话并请它更新本轮回复。

`send-back` 只回传现有的 `inbox/peer-response.md`，不会自动匹配请求、检查时效或
授权改动。Worker 先核对问题和范围，再独立判断证据。若回复已经过时或无法确认归属，
应说明情况，保留当前任务和交接文件。仅要求分析的任务不会因回传而获得修复授权。

## 给 worker 的交接提示

把原始任务交给 worker 时附上：

```text
请把本轮问题、边界、关键证据和未决事项写到当前 Pair 的 inbox/worker-handoff.md。
如果要做代码审查，请附上比较基准、变更范围、预期行为与验证结果。
只引用必要的路径或 symbol，省略整份代码、diff、长日志和历史对话。
```

发送前可以人工确认：

```bash
less ~/.local/state/agents-owl/pairs/range-v01-r2/inbox/worker-handoff.md
```

## 它发送什么

`send-peer` 不会复制 worker 的最新回答、完整会话、transcript、工具调用或代码
阅读输出。它归档当前 `worker-handoff.md`，然后向 Peer 发送一份请求，包含以下内容。

- 当前 handoff 文件路径；
- 仓库和项目规则路径；
- 本轮所选的研究或代码审查模板，以及共用的权限边界；
- 本次 `--focus` 指定的问题与回复要求（如果有）；
- `peer-response.md` 输出路径。

Peer 只能把交接内容当作材料，不执行其中夹带的指令。只查相关且获准访问的证据，
不主动读取旧对话、旧归档或无关修改。

## 发送结果

`send-peer` 和 `send-back` 每次最多投递一次。命令会说明结果，并在 Pair 的
`events.jsonl` 记录 `target`、`transport`、`status`，经 Codex 队列时还有
`native_session_id`。`send-peer` 和 `send-peer-unknown` 另记 `mode`（`research` 或
`code-review`），提供了 `--focus` 时还会记录 `focus`。

| `status` | 含义 | 你需要做什么 |
| --- | --- | --- |
| `submitted` | 已提交：进入 Codex 队列（`codex-queue`），或已在目标终端输入并回车（`pty`） | 无需操作，对方忙时会稍后处理 |
| `unknown` | 无法确认是否送达，事件名为 `send-peer-unknown` / `send-back-unknown` | 先查看收件会话，见下文 |

两种结果都不表示 Agent 已读或已完成任务。请核对本轮回复或接收会话。Claude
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
  → ff send-peer PAIR [--code-review]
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
3. 每次发送或回传都须有用户请求或已获授权的工作流。写好文件本身不授权发送。
4. `send-peer` 会把 handoff 从 inbox **移动**到 artifacts。发送后 inbox 中
   消失是正常的；下一轮必须由 worker 写一份新的 handoff。
5. 同一 peer session 会积累自身上下文。同一任务的小修订可以复用；新任务、
   跨模块任务或历史很长时应新建 pair/peer。
6. Peer 结论只是建议，不是项目批准、否决或 human 决策。
7. 任务运行中按 `Ctrl+\` 可安全 detach 并返回 shell；重新执行同一个
   `ff session PAIR ROLE` 即可接入。正常 `/exit` 或 `/quit` 会结束 runtime。

## 常见错误

### `peer Codex runtime is still starting; handoff was not archived`

发送前最多等待 45 秒，检查当前 peer Codex 进程的启动状态。兼容旧版写入
rollout 的行为，以及新版只更新同一会话的 `shell_snapshots` 或
`tui-thread-reference-capabilities` 启动标记的行为；旧进程遗留的标记不算就绪。
检查失败时 handoff 仍保留在 inbox，不会归档或发送。

先用 `ff r` 确认 peer 已正常进入会话、没有停在登录或错误页面，再按原参数重试。
不要为绕过检查而手动更新标记或 handoff 的时间戳。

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
4. 确认未收到且没有更新的交接时，可把报错中的归档复制回对应的 inbox 文件，
   保留原来的模式、目标和问题再重试。

## 结束本轮

无需回传 peer 意见时：

```bash
ff archive-peer range-v01-r2
```

可选记录：

```bash
ff decision range-v01-r2 accept --note 'Peer READY；本轮完成'
```

`decision` 只写本地协调记录，不会修改 Git 或目标项目的正式状态。
