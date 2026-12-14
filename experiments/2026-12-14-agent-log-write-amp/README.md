# Agent 后台任务日志写放大离线复现实验

复现 [Antigravity CLI Issue #1641](https://github.com/google-antigravity/antigravity-cli/issues/1641) 披露的经典工程缺陷：当 Agent 编排层对长跑后台任务每秒「截断并全量重写」日志文件时，随着日志增长，总写盘量呈 $O(N^2)$ 爆炸，导致 25 MB 的任务日志在 3.5 小时内产生数百 GB 磁盘写入。

## 实验内容

1. **真实磁盘 I/O 基准（400 次 1 KB 增量，最终日志 400 KB）**：
   - `full_rewrite`：每次收到新输出后截断文件并重写累计全部内容（模拟全量重写缺陷）。
   - `append_only`：以追加模式 `a` 仅写入新增的 1 KB 增量（正确实现）。
   - 对比两者的真实写入字节数、写放大倍数（Write Amplification Factor）与运行耗时。
2. **25 MB 长跑任务解析推演**：
   - 按原 Issue 实测参数（每 tick 增量 1 KB，长跑至 25 MB，约 25,600 次刷新）计算两种策略的理论累计写盘量，验证为何 25 MB 日志会放大到数百 GB 级别。

## 内网复现

仅使用 Python 3 标准库，完全离线，无需安装任何第三方依赖：

```bash
cd experiments/2026-12-14-agent-log-write-amp
python3 main.py
```

或使用仓库统一运行脚本：

```bash
python3 scripts/run_experiment.py experiments/2026-12-14-agent-log-write-amp
```
