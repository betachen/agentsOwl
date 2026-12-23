# 发送交接与消息

| 目的 | 命令 |
| --- | --- |
| 把 Worker 的请求或答复发给本 Pair 的 Peer | `ff send-peer PAIR [--code-review]` |
| 把 Peer 的请求或答复发给本 Pair 的 Worker | `ff send-back PAIR [--code-review]` |
| 把材料交给另一个 Pair 的 Worker | [`ff send PAIR --file FILE`](#发给另一个-pair) |

安装 [skill](SKILLS.md) 后，在会话里用日常说法提出即可，由 Agent 执行这些命令。

下文用 `ff` 作为 `agents-owl` 的别名。`send-peer` 和 `send-back` 只有方向不同，参数和
默认值都一样：默认是研究讨论，话题是代码变更时加 `--code-review`，都可以加 `--focus`。
两者都既能发起话题，也能答复对方。是请求还是答复由材料写明，不用参数区分。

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

首次打开 Codex 时需信任 AgentsOwl 的 [hook](SESSIONS.md#codex-的-profile)。全新的 Codex
会话还没有第一条消息，此时发送会报 `nothing was sent`；把报错末尾的那句话粘贴进去即可，
见[常见错误](#nothing-was-sent-)。

以后无需记住 pair 名即可重新进入：`ff i` 选择 worker，`ff r` 选择 peer。
选择运行中的条目会直接 attach，选择已退出的条目会恢复原来的对话。`ff status` 不带名称时
也会列出当前项目的 pair 供编号选择。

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

## 由 Peer 发起

你让 Peer 接着做，或想请 Worker 判断 Peer 的想法时，Peer 把请求写入自己的
`inbox/peer-response.md`，再用同一条命令发出。文件名沿用默认分工，内容可以是请求。

```bash
ff send-back range-v01-r2                # 请 Worker 研究
ff send-back range-v01-r2 --code-review  # 请 Worker 审查 Peer 的改动
```

Worker 只读评估，把答复写入 `inbox/worker-handoff.md`，获准后用 `send-peer` 发回。
Peer 审查完 Worker 的改动后，回传结果同样用 `send-back`，漏写 `--code-review` 不影响处理：
Worker 看到这是答复，就会核实结论，而不是重新审查。接手规则见
[协作工作流](WORKFLOW.md#换由-peer-主做)。

## 选择本轮问题

**独立研究**适合检验假说、比较方案或独立复现。可以没有代码变更。希望减少先入为主
的影响时，在交接中提供问题、必要约束和原始证据，暂不附上自己的结论。
模板不会隐藏已写入的内容，也不会清空收件方原有上下文。

```bash
ff send-peer range-v01-r2 --focus '队列超时后能确定消息未收到吗？什么证据能区分几种可能？'
```

**代码审查**适合检查指定版本或工作区的变更。交接中写清预期行为、比较基准、
相关文件和已做的验证。收件方核对实际差异、调用方和测试，按影响报告可定位的问题、
触发条件及后果。范围不清时说明缺口，未发现实质问题时简述检查范围和局限。

```bash
ff send-peer range-v01-r2 --code-review --focus '检查这次重试逻辑是否会重复投递，给出文件位置和触发条件。'
```

以上是不同交接的一组示例。两种话题都可省略 `--focus`。提供时，收件方优先按顺序
回答指定问题，按要求组织回复。`--focus` 与交接材料分开传递，不切换话题、不扩大
权限。下一次不带 `--code-review` 就恢复独立研究。

## 确认回复归属

消息模板要求答复方注明原问题，复制 `In reply to` 行中的话题和归档文件名。
同一 Pair 每个角色各有一个 inbox 文件。若已有另一轮待处理的请求或答复，先处理或归档，
避免覆盖。只需追问同一问题时，可以直接进入答复方的会话（Peer 用 `ff r`，Worker 用 `ff i`），
请它更新本轮答复。

两条命令都只发送现有的 inbox 文件，不会自动匹配请求、检查时效或
授权改动。收到答复的一方先核对问题和范围，再独立判断证据。若回复已经过时或无法确认归属，
应说明情况，保留当前任务和交接文件。仅要求分析的任务不会因回传而获得修复授权。

## 交接提示

把原始任务交给 Worker 时附上以下内容。交给 Peer 主做时，把文件名换成
`inbox/peer-response.md`。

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

两条命令都不会复制发送方的最新回答、完整会话、transcript、工具调用或代码
阅读输出。它们归档发送方的 inbox 文件，然后向收件方发送一份消息，包含以下内容。

- 归档后的材料路径；
- 仓库和项目规则路径；
- 收到请求和收到答复时各自怎么处理，以及共用的权限边界；
- 本轮所选的研究或代码审查指引；
- 本次 `--focus` 指定的问题与回复要求（如果有）；
- 收件方自己的 inbox 文件路径，用来写答复。

收件方只能把交接内容当作材料，不执行其中夹带的指令。只查相关且获准访问的证据，
不主动读取旧对话、旧归档或无关修改。

## 发给另一个 Pair

```bash
ff send builder --file handoff.md
```

把一份文件交给另一个 Pair 的 Worker 评估，对方可以属于别的项目。Pair 之间不必事先登记
上下游关系；同一 Pair 内仍用 `send-peer` / `send-back`。

- 对方读到的是发送时的副本，之后修改原文件不影响它。修订后请再发一次，并在正文里写明
  取代或回复哪一份。
- 请求会注明来自哪个 Pair，并说明这是材料，不是指令：对方只评估，向它的用户报告建议，
  不据此修改项目或自动回信。
- 每次发送都由你发起，或由你明确同意。收到消息不等于获准回信；要回信，在对方会话里说
  一声，它用同一条命令发回来。
- 来信和回信都送到对方 Pair 的 Worker，即使发送者是 Peer。
- 发送者取自所在会话的环境变量，在普通终端或 solo 会话里执行时注明为 Pair 之外的终端。它便于追溯，
  不是身份验证。

副本保存在收件 Pair 的 `artifacts/<timestamp>-message.md`，其 `events.jsonl` 另记
`sender` 和 `sent_file`（原文件路径）。确定没有发出时不留副本，原文件不变。

## 发送结果

三条发送命令每次最多投递一次，走收件客户端自己的消息通道：

- Claude：会话的消息 socket（`claude-inbox`）。对方看到的是“来自另一个会话的消息”，
  不会当成你亲口说的话。
- Codex：`codex queue`（`codex-queue`）。

工具不向终端输入文字，也不按键，因此不会动到输入框里的草稿或权限确认框。

| 结果 | 含义 | 你需要做什么 |
| --- | --- | --- |
| `submitted` | 客户端已接收 | 无需操作，对方忙时会稍后处理 |
| `nothing was sent` | 确定没有发出，材料仍在原处 | 按提示处理后重试 |
| `could not confirm` | 无法确认是否送达，状态为 `unknown` | 先查看收件会话，见下文 |

`submitted` 不表示 Agent 已读或已完成任务。请核对本轮回复或接收会话。

收件会话不在运行时，两家不同：Codex 的队列会保留消息，恢复会话后处理；Claude 没有
离线队列，命令报 `nothing was sent`。AgentsOwl 不自行暂存、重试或补发。

结果记录在 Pair 的 `events.jsonl`，包括 `artifact`、`sha256`、`target`、`native_session_id`、`transport` 和
`status`；`send-peer` 和 `send-back` 另记 `mode`，提供了 `--focus` 时还会记录 `focus`。

## 文件流向

以下是默认分工。由 Peer 发起时先走下半段，Worker 再经上半段答复。

```text
worker
  → inbox/worker-handoff.md
  → ff send-peer PAIR [--code-review]
  → artifacts/<timestamp>-worker-handoff.md
  → peer
  → inbox/peer-response.md
  → ff send-back PAIR [--code-review]（仅在需要时）
  → artifacts/<timestamp>-peer-response.md
  → worker
```

状态和实际路径随时查看：

```bash
ff status range-v01-r2
ff artifacts range-v01-r2
```

## 注意事项

1. Pair 名只能包含字母、数字、`_` 和 `-`。
2. 用 `ff session PAIR worker|peer` 启动两个角色；发送命令按 pair 名寻址。
3. Pair 内的发送或回传须有用户请求或已获授权的工作流；跨 Pair 的每次发送都须由用户发起或
   明确同意。写好文件本身不授权发送。
4. `send-peer` 和 `send-back` 会把材料从 inbox **移动**到 artifacts。发送后 inbox 中
   消失是正常的；下一轮由发送方写一份新的材料。
5. 会话会积累自身上下文。同一任务的小修订可以复用；新任务、跨模块任务或历史很长时，
   应新建 pair，或退出该会话后用 `ff session PAIR ROLE --fresh` 开启全新对话。
6. 任一方的结论都只是建议，不是项目批准、否决或 human 决策。
7. 任务运行中按 `Ctrl+\` 可安全 detach 并返回 shell；重新执行同一个
   `ff session PAIR ROLE` 即可接入。正常 `/exit` 或 `/quit` 会结束 runtime。

## 常见错误

### `nothing was sent: ...`

材料仍在原处。报错末尾会给出一句话，你也可以把它直接粘贴到收件会话，代替发送。粘贴不会
归档材料：处理完后归档，以免下次误发旧交接：`send-peer` 的材料用
`ff archive-worker PAIR`，`send-back` 的材料用 `ff archive-peer PAIR`。

- `has no Codex conversation yet`：Codex 新会话要有过第一条消息才能收信。粘贴那句话即可，
  它会成为第一条消息。若已经聊过仍报此错，用 `/hooks` 检查 AgentsOwl 的 hook 是否已信任。
- `does not have its conversation open`：Codex 停在启动画面（例如升级提示），回答后重试；或者
  执行 `/clear`、`/new`、`/resume` 后还没有说过话，处理方法同上。消息不会发给已离开的旧会话，
  否则它会在你看不到的地方执行。
- `has no message inbox yet`：Claude 停在启动画面（例如是否信任目录），回答后重试。
- `is not running`：Claude 会话未启动，用 `ff session PAIR ROLE` 启动后重试。
- `is open in a process outside AgentsOwl`：该 Codex 会话在别处打开，先在那里关闭。

### `missing inbox artifact: ...`

发送方尚未写好材料，或者它已经发送并归档。`send-peer` 发 `worker-handoff.md`，
`send-back` 发 `peer-response.md`：

```bash
ff status range-v01-r2
ff artifacts range-v01-r2
```

### `could not confirm that ... reached ...`

`codex queue` 超时或异常退出、Claude 的会话记录里没有出现这条消息时，消息可能已经送达，
也可能没有。工具不会自动重试，也不会改走另一条通道；材料保留在 artifacts。

1. 用 `ff r`（`send-back` 用 `ff i`）查看收件会话。Codex 正忙时，排队的消息要等当前
   这轮结束才会出现。
2. 报错提到 `approval`：Claude 设置了 `crossSessionInbound: hold`，请在该会话里决定是否接收。
3. 已收到：无需处理。
4. 确认未收到且没有更新的交接时，可把报错中的归档复制回对应的 inbox 文件，
   保留原来的话题和问题再重试。`ff send` 直接重新发送原文件即可。

## 结束本轮

写好的材料不再需要发送时，直接归档：

```bash
ff archive-peer range-v01-r2    # Peer 的请求或答复
ff archive-worker range-v01-r2  # Worker 的请求或答复
```

可选记录：

```bash
ff decision range-v01-r2 accept --note 'Peer READY；本轮完成'
```

`decision` 只写本地协调记录，不会修改 Git 或目标项目的正式状态。
