# 百级相似 API 工具目录的初筛器召回与上下文压缩对比

## 背景

IBM Research 在《Harness Engineering Through Configuration: What VAKRA Taught CUGA》中指出：当企业系统暴露上百个名称与参数结构相近的 API 时，直接把全部工具定义塞进开源权重模型的上下文，极易导致选错工具或编造参数；在模型选择工具之前增加一层可配置的初筛器（`shortlister`），贡献了约 30% 的整体提分。

本实验用纯 Python 标准库构造了一个包含 **120 个高度相似企业 API**（覆盖订单、发票、审批、库存、工单、审计 6 个域、每域 20 个版本/变体接口）的离线目录和 24 条多约束查询，对比三种策略：

1. **全量注入（No Shortlister）**：把 120 个工具的 JSON Schema 全部送入提示词（基线 token 开销 100%）。
2. **纯描述 BM25 初筛（Desc-Only Top-8）**：仅按自然语言描述文本做 BM25 检索，取前 8 个候选。
3. **混合结构化初筛（Hybrid Top-8）**：综合工具名分词、参数字段名与描述词频（对动作词、域标签与必填参数加权），取前 8 个候选。

## 内网复现

本实验仅使用 Python 3.10+ 标准库，无需联网、无需 GPU、无需安装第三方包：

```bash
cd experiments/2026-12-04-tool-shortlister-bench
python3 main.py
```

## 预期输出

- 将 120 个工具压缩为 Top-8 候选，工具定义上下文 token 下降超过 93%。
- 混合结构化初筛器在 24 条查询上的 Top-8 召回率达到 100%，并显著优于纯描述 BM25 初筛器。
