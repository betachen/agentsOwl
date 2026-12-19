# Alchemist 接入说明

## 项目入口

以下路径相对 Alchemist 仓库根目录。worker 和 peer 使用同一份 `AGENTS.md` 导航。
先读 `docs/CONSTITUTION.md` 和 `docs/ARCHITECTURE.md`，再按 `docs/README.md` 查阅任务所需的契约、规范和记录。
项目宪法由 Human 裁决，优先于其他项目文档。归档只供追溯。

Alchemist 自主维护量化交易系统，接入由 Sieve 研究、认可并定版的策略。
工程评审查 `docs/review/README.md`，待办查 `docs/records/issues.md`，治理变更查 `docs/records/governance.md`。
peer 只提供有证据的建议。AgentsOwl 的本机记录不授予操作权限，也不替代项目记账。

## 固定 pair 的入口更新

Alchemist 的 `.agents-owl.json` 指定协作提示中的文件列表。列表变化后，在 Alchemist 仓库根目录
对受影响的固定 pair 执行 `agents-owl init <pair>`，再用 `agents-owl status <pair>` 核对路径。
刷新只更新后续提示使用的索引，已发出的交接内容保持原样。

## 当前 shell 入口

在 Alchemist 仓库根目录使用已配置的 `ff` 别名。

```text
ff          列出全部 Alchemist 会话，编号选择后执行 action
ff i        只列 worker 会话（包含固定 pair）
ff r        只列 peer 会话（包含固定 pair）
ff impl     新建受断线保护的 Claude worker；交互输入本次 topic
ff review   新建受断线保护的 Codex peer；输入相同 topic 即关联
```

一个 topic 完成后在 `ff` 中选择 `finish`，后续主题使用 `ff impl` 新建会话。
需要直接命令操作时，session selector 可使用原生 ID、唯一名称或
`provider:native_session_id`。

五个入口统一由 AgentsOwl 的透明 PTY 保护。SSH 突然断开后，agent 继续运行；
重新登录并执行 `ff`、`ff i` 或 `ff r`，选择 `running` 会话 attach。正常使用
Claude `/exit` 或 Codex `/quit` 时，保护 runtime 随进程结束，原生历史不变。
