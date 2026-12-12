# 验证本地 MCP 服务的 DNS 重绑定 Host/Origin 守卫与路径匹配防回溯

本实验对应日报条目 `2026-12-12-fastmcp-v4-2-9-security`（PrefectHQ/fastmcp v4.2.9 默认启用回环地址 `Host`/`Origin` 校验返回 `421`，并修复资源模板路径分割匹配边界与慢回溯问题）。

## 实验目的

大量本地开发与桌面端 Agent 使用绑定在 `127.0.0.1` 或 `localhost` 的 HTTP MCP 服务。若服务不校验 `Host` 与 `Origin` 请求头，浏览器打开的恶意网页即可利用 DNS 重绑定或跨站请求直接调用本机 MCP 工具。同时，支持在单段路径内拆解多变量的资源模板（如 `{name}.{ext}`）若正则设计不当，易被超长失配路径或尾部多余分隔符（如 `a.b.`）击穿。

本实验用纯 Python 标准库离线验证：
1. **回环 Host/Origin 守卫**：对比无守卫服务与 FastMCP v4.2.9 风格守卫在 30 组正常本地请求、白名单隧道请求与 DNS 重绑定攻击请求上的状态码与拦截率。
2. **有界资源模板匹配**：验证 `{name}.{ext}` 拒绝尾部多余分隔符 `a.b.`，并在超长失配 URI（50,000 字符）上以亚毫秒线性时间拒绝。

## 内网复现

仅依赖 Python 3 标准库，无需联网或安装第三方包：

```bash
python3 experiments/2026-12-12-mcp-loopback-rebinding-guard/main.py
```

或通过仓库统一脚本运行：

```bash
python3 scripts/run_experiment.py experiments/2026-12-12-mcp-loopback-rebinding-guard --out /tmp/exp_1212.json
```
