# 稀疏 MoE 显存专家缓存与并发批处理仿真

验证 `chonk.cpp` 在单卡 24 GB 显存运行 95B 稀疏 MoE 模型时的核心机制：
1. **频次感知显存缓存（LFU vs LRU）**：真实 MoE 路由服从偏态分布，在显存常驻 37.5% 专家槽位时，纯 LRU 在大 batch 下容易被冷门专家冲刷抖动，而频次感知策略能稳住热门专家；
2. **并发批处理摊销（Concurrent Batch Amortization）**：多个并发请求在同一层合并去重专家集合后再触发 PCIe 拉取，将冷门专家的搬运开销分摊到 8 个并发 token 上。

## 内网复现

仅使用 Python 3 标准库，无需联网、无需 GPU，直接运行：

```bash
python3 main.py
```

预期输出包含 `[PASS]`、各配置指标 `METRIC:` 及汇总 `RESULT:`。
