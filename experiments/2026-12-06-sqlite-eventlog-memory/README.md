# 不可变 SQLite FTS5 事件日志与预压缩摘要记忆召回对比

## 背景

Hatchery 在《The bitter lesson for agent memory》中指出：传统专用记忆库在写入期提前将历史压缩为摘要或原子事实，往往因为猜错未来查询而丢失关键细节（例如数据库 Schema 迁移后的新列名 `prc_v2`）；相反，保留不可变原始事件日志并让 Agent 在查询期执行 SQLite FTS5 全文搜索与只读 SQL 尾部查询，反而同时在准确率与成本上领先。

本实验用 Python 内置 `sqlite3` 与 `FTS5` 虚表构造了 60 条跨会话工程事件日志（包含 5 处中途 Schema 迁移、接口路径变更与配置键更新），对比：

1. **写入期有损摘要记忆（Lossy Summary）**：在不知道未来问题的前提下按固定模板压缩每轮会话，仅保留高层事件摘要。
2. **原始事件日志 + FTS5 + SQL 尾部查询（Raw Event Log）**：先用 FTS5 定位关键迁移事件序号 `seq`，再用 SQL 读取 `seq >= pos` 的最新有效字段值。

## 内网复现

本实验仅依赖 Python 3.10+ 标准库（内置 `sqlite3` 含 FTS5），无需联网、无需 GPU、无需安装第三方包：

```bash
cd experiments/2026-12-06-sqlite-eventlog-memory
python3 main.py
```

## 预期输出

- 原始事件日志 + FTS5 + SQL 尾部检索在 5 项跨会话精确召回测试上达到 100% 准确率，显著高于写入期有损摘要基线。
- 单次 FTS5 + SQL 检索耗时低于 1 ms，完整日志查询仅返回命中窗口而非整段历史。
