# System 1 确定性工具编译器消除本地模型参数幻觉演示

## 实验目的

论文 *System 1 agents: a method for local, reliable and fast agentic AI*（arXiv:2611.21053）指出：在本地部署开源模型执行敏感工具调用时，自由生成文本的 LLM 有 5.5%–19.7% 的工具调用会夹带「编造的参数值」，且编造值会在后续多步流程中持续污染结果。论文提出 **System 1 Agent**：用确定性编译器把每个工具的 Schema 与用户请求转成封闭多选题（候选项严格限定在「请求中实际出现的实体 + Schema 枚举 + 明确拒答/缺省」之内），从结构上杜绝自由文本编造。

本实验用纯 Python 标准库构造 4 个常见研发运维工具（`query_order`、`rollback_release`、`search_logs`、`create_ticket`）与 6 条测试请求（含 1 条超出工具范围应拒答、1 条缺少必填参数应拒答而非瞎猜），对比：

1. **自由生成基线（Free-Text Baseline）**：模拟本地小模型常见的参数编造（猜 `env="prod"`、编造 `service_id`、对无对应工具的请求硬调不存在的工具）；
2. **System 1 确定性编译器（System 1 Compiler）**：按 Schema 约束和请求词元自动构造封闭候选集，通过单步打分决策器选择工具与参数，验证 **0% 参数编造率** 与 **100% Schema 合规率**。

## 文件说明

- `main.py`：包含工具 Schema 定义、封闭多选题编译器、单步决策器、自由生成对照样本与全部断言。
- `experiment.json`：实验元数据。
- `requirements.txt`：无第三方依赖（仅使用 Python 3 标准库）。

## 内网复现

在任意安装了 Python 3.9+ 的离线/内网环境中执行：

```bash
cd experiments/2026-11-30-system1-schema-tool-compiler
python3 main.py
```

若程序退出码为 `0` 且全部断言打印 `[PASS]`，说明 System 1 封闭候选编译机制验证通过。团队在用自部署中小参数开源模型对接高风险内部 MCP（如回滚、工单、查库）时，可在网关层引入类似的「请求实体抽取 + Schema 枚举白名单 + 缺失必填项强制拒答」校验，把编造参数挡在执行前。
