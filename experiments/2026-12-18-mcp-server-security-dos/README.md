# MCP 官方服务集 v2.9.0 安全修复离线复现实验

复现 [modelcontextprotocol/servers v2.9.0](https://github.com/modelcontextprotocol/servers/releases/tag/v2.9.0) 修复的两项高危缺陷：
1. **`@modelcontextprotocol/server-filesystem 2.5.0`（`GHSA-rppc-7pwm-qf4p`）**：旧版 `read_text_file(head=...)` 每读取 1 KiB 就把已累计的全部缓冲区重新扫描一次换行符，遇到无换行大文件时退化为 $O(N^2)$ CPU 拒绝服务（8 MiB 文件耗时约 35 秒）；修复版改用 64 KiB 分块单遍扫描，复杂度降至 $O(N)$。
2. **`mcp-server-git 2026.12.18`（`GHSA-3vc8-qc33-7g2j`）**：旧版 `git_remote` 凭据脱敏仅匹配标准 URL，导致 `ext::ssh ... token=...` 命令行远端与 `//user:secret@host/repo.git` 协议相对地址把明文凭据原样返回给模型；修复版将非 URL 的 `<transport>::...` 统一脱敏为 `<transport>::<redacted>`，并同步覆盖协议相对 URL。

## 内网复现

仅使用 Python 3 标准库与自动清理的临时文件，完全离线，无需安装任何第三方依赖：

```bash
cd experiments/2026-12-18-mcp-server-security-dos
python3 main.py
```

或使用仓库统一运行脚本：

```bash
python3 scripts/run_experiment.py experiments/2026-12-18-mcp-server-security-dos
```
