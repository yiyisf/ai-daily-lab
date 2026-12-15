# 4-bit 低精度异步 RL 权重同步：最近舍入 vs 随机舍入离线实测

复现论文 [Stochastic Rounding Enables End-to-End Low-Precision Asynchronous RL (arXiv:2612.18291)](https://arxiv.org/abs/2612.18291) 揭示的关键现象：在 4-bit 量化推理与异步 RL 后训练中，若权重同步沿用常规**最近舍入（Round-to-Nearest, RTN）**，单步微小的 RL 更新因小于半个量化步长而被全部清零，导致训练端主权重在学习、而线上服务的 4-bit 权重纹丝不动；仅将同步步骤改为**随机舍入（Stochastic Rounding, SR）**，即可无偏追踪主权重演进。

## 实验内容

在纯 Python 标准库下构建 2,048 个模拟权重（4-bit 均匀量化网格，步长 `delta = 0.25`）：
1. 每步向全精度主权重施加微小正向 RL 更新（单步 `lr_step = 0.002`，远小于半步长 `0.125`），共迭代 200 步（累计漂移 `+0.40`，超过 1.5 个量化格）。
2. 每步同步到 4-bit 推理权重时分别测试：
   - **RTN（最近舍入）**：每次把上一步的 4-bit 权重加微调后再就近取整，模拟低精度原地更新卡死；以及主权重同步的阈值滞后效应。
   - **SR（随机舍入）**：按小数部分占比以概率向上/向下取整，使期望值严格等于真实更新值。
3. 对比两种策略在 200 步后的**累计更新捕获率**、**权重均值绝对误差**与**低精度原地更新下的权重移动比例**。

## 内网复现

仅使用 Python 3 标准库，完全离线，无需 GPU 或任何第三方依赖：

```bash
cd experiments/2026-12-15-stochastic-rounding-rl
python3 main.py
```

或使用仓库统一运行脚本：

```bash
python3 scripts/run_experiment.py experiments/2026-12-15-stochastic-rounding-rl
```
