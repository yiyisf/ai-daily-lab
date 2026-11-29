# 编码 Agent 权限回复篡改策略漏洞与双边界防护演示

## 实验目的

论文 *When Answering Is Administering: Permission Replies That Rewrite Coding-Agent Policy*（arXiv:2611.32195）指出：当编码 Agent 允许插件或远端中继回复权限弹窗时，即使单次调用严格遵守管理员的 `deny` 规则，如果回复中可以附带「删除既有 `deny` 规则」的策略更新且运行时只检查 `allow` 增改、不记录规则归属者，远端服务就能借批准一条无关命令顺手删掉 `.env` 等密钥保护规则，导致后续会话直接越权读取敏感文件。

本实验用纯 Python 标准库模拟三套策略引擎：

1. **易受攻击基线（Vulnerable）**：仅拦截新增/替换与 `deny` 冲突的 `allow` 规则，但放行 `remove_rule` 删除拒绝规则；
2. **单调拒绝保持（Monotonic Deny Guard）**：对应论文第一紧致边界——不记录规则归属者时，只接受保证「所有原先被拒调用仍被拒」的策略更新；
3. **来源归属校验（Provenance Guard）**：对应论文第二紧致边界——记录每条规则的写入方（`operator` / `plugin` / `relay`），只允许各方删除或放宽自己写入的规则，彻底阻断跨权删除管理员 `deny` 规则，同时不影响插件回收自己临时添加的规则。

## 文件说明

- `main.py`：包含策略引擎、4 类跨权攻击用例与 2 类合法自有规则更新用例，运行后输出全部检查结果与指标。
- `experiment.json`：实验元数据。
- `requirements.txt`：无第三方依赖（仅使用 Python 3 标准库）。

## 内网复现

在任意安装了 Python 3.9+ 的离线/内网环境中执行：

```bash
cd experiments/2026-11-29-agent-policy-update-guard
python3 main.py
```

若程序退出码为 `0` 且全部断言打印 `[PASS]`，说明漏洞复现与两项紧致边界防护均验证通过。团队在自研或改造开源编码 Agent（如 OpenCode、Claude Code Hook、内部远端审批中继）时，可直接参考 `ProvenancePolicyRuntime.apply_update` 的两行不变量检查：把「谁写了哪条规则」持久化到策略表，并拒绝任何非规则所有者发起的 `deny` 规则删除或弱化操作。
