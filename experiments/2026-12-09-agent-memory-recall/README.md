# 验证编码 Agent 记忆检索中分块配额与对话框定的召回增益

本实验对应日报条目 `2026-12-09-hf-recall-eval-funes`（Hugging Face 发布的编码 Agent 记忆基准 `recall-eval` 与本地记忆工具 `funes` 1.14.0）。

## 实验目的

在真实编码 Agent 会话中，单次任务往往夹杂数十条冗长的 `tool_result`（终端日志、文件 diff、测试输出），而用户最终做出的决策或测试结论往往是一句简短回复（例如“选方案二”或“根本原因是测试不够真实”），既不重复最初的问题关键词，又远离提问消息。

本实验用纯 Python 标准库构造 150 组编码会话并实现 BM25 检索，对比三种策略在 Top-8 命中上的表现：
1. **单池 BM25（single_pool_bm25）**：所有消息混在一个检索池中竞争 Top-8，冗长的 `tool_result` 容易挤占候选名额。
2. **分块类型等额配额（block_type_equal_pool）**：分别在 `text`、`thinking`、`tool_use`、`tool_result` 四类消息中检索并分配等额候选席位。
3. **等额配额 + 对话轮次框定（equal_pool_plus_exchange_framing）**：命中某次任务讨论时，自动附带该轮对话的开场提问与收尾结论消息，找回不含原始关键词的简短答案。

## 内网复现

仅依赖 Python 3 标准库，无需联网或安装第三方包：

```bash
python3 experiments/2026-12-09-agent-memory-recall/main.py
```

或通过仓库统一脚本运行：

```bash
python3 scripts/run_experiment.py experiments/2026-12-09-agent-memory-recall --out /tmp/exp_1209.json
```
