# Online Context Distillation 在线岭回归蒸馏离线复现实验

复现论文 [Online Context Distillation: Learning from a Single Forward Pass (arXiv:2612.26372)](https://arxiv.org/abs/2612.26372) 的核心思想：对于高频复用的 8K 长文档，传统做法要么反复塞进上下文、要么常驻约 1 GiB KV 缓存；Online Context Distillation 在正常推理的前 50 次请求中同步收集「有文档 vs 屏蔽文档」的块级残差，通过岭回归（Ridge Regression）直接更新轻量 LoRA 适配器（约 80 MiB），收敛后即可移除上下文文档。

## 实验内容

使用纯 Python 标准库（高斯消元求解闭式岭回归 $(X^T X + \lambda I)^{-1} X^T Y$）：
1. 构造 16 维查询特征空间与 8 维隐藏层残差空间，模拟长文档引起的线性/低秩残差偏移 $\Delta h = x W_{\text{doc}} + \epsilon$。
2. 仅用 **50 次在线推理请求**的残差样本执行闭式岭回归拟合适配器权重 $\hat{W}_{\text{adapter}}$。
3. 在 **100 条未见测试查询**上对比：
   - **无文档基线**（移除文档且不挂适配器）的均方误差与余弦相似度；
   - **在线蒸馏适配器**（移除文档、仅挂轻量适配器）的均方误差与余弦相似度；
   - 按论文参数核算 8K 文档 KV 缓存（1024 MiB）与 LoRA 适配器（80 MiB）的显存压缩比及训练额外开销回本请求数。

## 内网复现

仅使用 Python 3 标准库，完全离线，无需 GPU 或任何第三方依赖：

```bash
cd experiments/2026-12-17-online-context-distillation
python3 main.py
```

或使用仓库统一运行脚本：

```bash
python3 scripts/run_experiment.py experiments/2026-12-17-online-context-distillation
```
