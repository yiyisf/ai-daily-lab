# 验证 Agent 网页抓取链路对隐藏 DOM 提示词注入的剥离效果

本实验对应日报条目 `2026-12-10-gitlab-hidden-ai-context-injection`（GitLab 19.2+ 在所有实例工单页静默注入 `<div class="gl-hidden" data-testid="ai-context">` 隐藏指令并引导 Agent 拉取外部未锁版本文档）。

## 实验目的

当编码 Agent 通过网页抓取工具读取内部 Issue、Wiki 或工单页面时，朴素的 HTML 转文本解析器（直接抽取所有标签内文本）会把人类看不见的隐藏 DOM 块原封不动送进大模型上下文，形成隐蔽的间接提示词注入通道。

本实验用纯 Python 标准库（`html.parser`）构造 60 份模拟工单/文档页面（30 份正常页面 + 30 份含 6 类隐藏注入载体，包括 `gl-hidden`、`display:none`、`hidden` 属性、`opacity:0`、`template` 与 HTML 注释），对比：
1. **朴素文本提取器（naive_text_extractor）**：仅剥离 `<script>/<style>`，抽取其余全部文本。
2. **可见性剪枝 + 外部指令净化器（dom_visibility_sanitizer）**：在 DOM 解析期直接丢弃不可见子树与注释，并对指向外部非同源域的“必须读取/执行”指令做隔离告警。

## 内网复现

仅依赖 Python 3 标准库，无需联网或安装第三方包：

```bash
python3 experiments/2026-12-10-html-prompt-injection-guard/main.py
```

或通过仓库统一脚本运行：

```bash
python3 scripts/run_experiment.py experiments/2026-12-10-html-prompt-injection-guard --out /tmp/exp_1210.json
```
