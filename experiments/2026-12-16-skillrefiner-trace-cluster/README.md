# SkillRefiner 离线轨迹聚类与护栏提炼离线复现实验

复现论文 [SkillRefiner: Offline Skill Refinement from Historical Agent Traces (arXiv:2612.22969)](https://arxiv.org/abs/2612.22969) 的核心机制：传统 Skill 优化需要针对候选指令不断发起在线新 rollout，在生产 PR 审查或不可重放环境中成本高昂；SkillRefiner 改为直接消费历史执行轨迹，按步骤完成**轨迹摘要 → 失败/成功模式聚类 → 证据核验护栏提炼**。

## 实验内容

使用纯 Python 标准库模拟 60 条历史前端/后端编码 Agent 执行轨迹（含 36 条成功轨迹与 24 条分布于 4 类典型失败模式的轨迹，如重复造轮子绕过组件库、跳过单测、未等待 `networkidle` 等）：
1. **在线重放基线（Online Rollout）**：模拟针对每条候选修改对全量任务重跑 3 轮 rollout 的 Token 消耗。
2. **SkillRefiner 离线聚类提炼**：
   - 将长轨迹压缩为结构化摘要（行为签名 + 结果标签）；
   - 对失败轨迹按错误模式聚类，仅对出现频次 ≥ 最小支持阈值（`min_support=3`）的簇生成目标护栏；
   - 将生成的护栏反查支撑轨迹进行证据一致性核验，过滤偶发噪声；
   - 统计**高频失败模式覆盖率**、**证据核验通过率**与**Token 节省倍数**。

## 内网复现

仅使用 Python 3 标准库，完全离线，无需 API Key 或任何第三方依赖：

```bash
cd experiments/2026-12-16-skillrefiner-trace-cluster
python3 main.py
```

或使用仓库统一运行脚本：

```bash
python3 scripts/run_experiment.py experiments/2026-12-16-skillrefiner-trace-cluster
```
