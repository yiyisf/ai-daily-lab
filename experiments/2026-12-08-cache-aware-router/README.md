# 模拟多模型路由中的 Prompt Cache 命中率与成本拐点

本实验对应日报条目 `2026-12-08-github-copilot-fusion-routing`（GitHub Copilot Fusion 提出的缓存敏感型多模型路由架构）。

## 实验目的

在多轮编码 Agent 会话中，对话前缀随轮次不断膨胀，Prompt Cache（缓存读取通常仅为未缓存输入的 1/10 价格）是决定成本的核心因素。如果路由器逐轮在不同模型之间频繁切换，每次切换都会击穿前序上下文的 KV 缓存，迫使新模型重新计算整段前缀。

本实验用纯 Python 标准库离线模拟 200 场 20 轮编码会话，对比三种路由策略：
1. **纯前沿模型（frontier_only）**：所有轮次使用昂贵的前沿模型，缓存命中率高，但单价昂贵。
2. **逐轮切换路由（naive_per_turn_router）**：简单轮次切快模型、复杂轮次切前沿模型；每次切换都会击穿前缀缓存。
3. **根模型锁定 + 旁路级联（fusion_cache_aware_cascade）**：由快模型作为根模型持续持有对话前缀（保持高缓存命中），仅在复杂轮次触发无状态的前沿专家评审/修正，不破坏主会话缓存。

## 内网复现

仅依赖 Python 3 标准库，无需联网或安装第三方包：

```bash
python3 experiments/2026-12-08-cache-aware-router/main.py
```

或通过仓库统一脚本运行：

```bash
python3 scripts/run_experiment.py experiments/2026-12-08-cache-aware-router --out /tmp/exp_result.json
```
