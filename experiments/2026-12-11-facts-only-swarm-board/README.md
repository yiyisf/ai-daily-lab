# 验证多 Agent 通信中“仅转发事实黑板”对群体从众谬误的抑制效果

本实验对应日报条目 `2026-12-11-hf-training-swarms-part-2`（Hugging Face 团队在 HiddenBench 上验证多 Agent 通信协议：普通自由黑板准确率仅 36.9%，而只转发证据线索的事实黑板高达 95.9%–97.2%）。

## 实验目的

在多 Agent 协同决策中，常见直觉是“让 Agent 在群聊里自由讨论观点就能集思广益”。但 HiddenBench 实测表明，当存在诱导性干扰项（decoy）时，自由讨论会把早期错误共识迅速传染给持有关键事实的成员，产生严重从众谬误。

本实验用纯 Python 标准库离线模拟 400 组 4-Agent 信息分散决策任务，对比三种协议：
1. **独立投票（independent_vote_maj4）**：4 个 Agent 各自基于私有线索独立投票，不通信。
2. **自由观点黑板（opinion_blackboard）**：Agent 在共享黑板上发布自己的候选结论与理由，其他成员受从众压力影响。
3. **仅转发事实黑板（facts_only_blackboard）**：由宿主软件强制拦截任何结论/推荐语句，仅允许向黑板投递可验证的原始事实线索。

## 内网复现

仅依赖 Python 3 标准库，无需联网或安装第三方包：

```bash
python3 experiments/2026-12-11-facts-only-swarm-board/main.py
```

或通过仓库统一脚本运行：

```bash
python3 scripts/run_experiment.py experiments/2026-12-11-facts-only-swarm-board --out /tmp/exp_1211.json
```
