# Alchemist 接入说明

## 项目入口

以下路径相对 Alchemist 仓库根目录。worker 和 peer 使用同一份 `AGENTS.md` 导航。
先读 `docs/CONSTITUTION.md` 和 `docs/ARCHITECTURE.md`，再按 `docs/README.md` 查阅任务所需的契约、规范和记录。
项目宪法由 Human 裁决，优先于其他项目文档。归档只供追溯。

Alchemist 自主维护量化交易系统，接入由 Sieve 研究、认可并定版的策略。
工程评审查 `docs/review/README.md`，待办查 `docs/records/issues.md`，治理变更查 `docs/records/governance.md`。
受邀评估的一方只提供有证据的建议，由谁修改项目由用户决定。AgentsOwl 的本机记录不授予操作权限，也不替代项目记账。

## 固定 pair 的入口更新

Alchemist 的 `.agents-owl.json` 指定协作提示中的文件列表。列表变化后，在 Alchemist 仓库根目录
对受影响的固定 pair 执行 `agents-owl init <pair>`，再用 `agents-owl status <pair>` 核对路径。
刷新只更新后续提示使用的索引，已发出的交接内容保持原样。

## 当前 shell 入口

在 Alchemist 仓库根目录使用已配置的 `ff` 别名。

```text
ff                      列出全部 Alchemist pair，1 进入 worker，1p 进入 peer
ff i                    只列 worker
ff r                    只列 peer
ff init PAIR            新建 pair；加 --codex-worker 改用 Codex worker / Claude peer
ff session PAIR worker  启动、恢复或接入该 pair 的 worker；peer 同理
```

所有会话统一由 AgentsOwl 的透明 PTY 保护。SSH 突然断开后，agent 继续运行；
重新登录并执行 `ff`、`ff i` 或 `ff r`，选择 `running` 会话 attach。正常使用
Claude `/exit` 或 Codex `/quit` 时，保护 runtime 随进程结束，原生历史不变。
