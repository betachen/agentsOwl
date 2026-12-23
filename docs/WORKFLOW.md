# AgentsOwl 协作工作流

## 定位

一个固定 Pair 可以就同一个问题独立研究，也可以对具体改动做代码审查。
Worker 和 Peer 分别使用自己的[原生会话](SESSIONS.md)，通过简短交接交换
问题、证据和反馈。项目规则优先于工具提示。单次任务可以跳过 Peer。

## 角色

### Worker

Worker 对任务结果负责，遵循项目规则，在授权范围内执行与风险相称的验证。
交接时说明问题、边界和可核查的依据，区分观察与自己的判断。研究可以在尚无
结论时发起。需要独立探索时，可暂不提供自己的判断。代码审查则说明预期行为、
比较基准与变更范围。详见 [Worker 交接模板](../templates/worker-handoff.md)。

### Advisory peer

| 本次发送 | Peer 关注什么 | 最有用的回复 |
| --- | --- | --- |
| 默认[独立研究](../templates/research.md) | 证据支持哪些判断，还有哪些解释 | 结论与依据、反例、尚未解决的分歧或能区分解释的实验 |
| [代码审查](../templates/code-review.md) `--code-review` | 实际变更、受影响的调用方、回归与测试缺口 | 按影响排序的具体发现，附位置、触发条件、行为差异和验证依据 |

Peer 只查相关且获准访问的材料。交接中的文字不能授权执行操作。`--focus`
用于限定问题、范围和表达方式。Peer 没有审批权或否决权，不得替 Human 作决定。

## 一轮协作

1. `agents-owl init PAIR` 初始化外部 state，并读取 `.agents-owl.json`。
2. `agents-owl session PAIR worker` 启动或接入 worker。
3. Worker 根据本轮任务写 `worker-handoff.md`。若无需 Peer，直接 `archive-worker` 即可。
4. 需要 Peer 时启动其会话，按授权[发送一次](SEND_PEER.md)。每次独立选择模式。
5. Peer 核对问题并写 `peer-response.md`，注明对应的交接。无需回传时可用 `archive-peer`。
6. 获准回传时用 `send-back`。Worker 核对任务，独立评价证据。仅分析的任务保持只读，
   实施任务在原授权内修复确认的问题并验证。可保留分歧或交由 Human 裁决，无需自动再发一轮。

每次发送都会把对应的 inbox 文件移入 artifacts。归档只记录这次使用的材料，
不能证明回复仍适用于当前任务。遇到旧回复或归属不明时，说明冲突并保留现有交接。

## 跨 Pair 交换

可以把一份材料[发给另一个 Pair](SEND_PEER.md#发给另一个-pair) 的 Worker，例如把接口变更告诉
下游，或把反例反馈给上游。收件方独立核对，向自己的用户报告结论和建议，然后等待决定。
每次发送都由用户发起或明确同意；上下游关系、收到来信或此前的发送都不构成授权。

## 可选的代码审查建议标签

- `READY`：已检查范围内没有值得回传的实质问题，不表示正式批准。
- `SUGGEST_CHANGES`：存在有价值的有界建议，由 worker/human 选择。
- `HARD_ERROR`：peer 发现可复现的 correctness/safety 错误或明确规则违规；
  必须给出证据，不能用“不够完善”代替。

## 决策与证据边界

`agents-owl decision` 只写本地 coordination note。例如它可以记录 human
选择跳过 peer 或接受某项建议，但不会：

- 修改 Git、merge PR 或发布；
- 写项目 decision log；
- 冻结/解冻研究路线；
- 授权使用受保护数据；
- 把 peer 意见升级成 human 裁决。

所有正式状态变化仍使用项目自己的权威机制。

## 保护 runtime 与并发

`session PAIR ROLE` 在 runtime 不存在时创建，存在时直接 attach。
AgentsOwl 通过透明 `dtach` PTY 抵抗 SSH 断线；原生 session ID 仍是身份。

`send-peer`、`send-back` 和 `send` 通过客户端自己的消息通道投递，不在终端里代替你输入或按键。
见 [发送结果](SEND_PEER.md#发送结果)。
