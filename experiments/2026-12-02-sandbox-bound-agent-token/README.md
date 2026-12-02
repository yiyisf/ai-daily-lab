# 沙盒绑定加密令牌与外置出口代理防 LLMjacking 演示

## 实验目的

Figma 安全工程团队在 2026 年 12 月 2 日发布的文章《How we secure Figma's multiplayer agent platform》中指出：在不可信代码与 Agent 共存的沙盒里，一旦把明文令牌（如 API Key 或 JWT）放进环境变量，恶意代码或滥用者就能拷贝令牌并在沙盒外重放盗刷模型额度（LLMjacking），或者借共享辅助函数越权访问同一用户的其他文件、甚至把敏感资料 POST 上传到公网网盘。

本实验用纯 Python 标准库离线复现 Figma 落地的四层外置防护机制：

1. **沙盒绑定加密令牌（AEAD 思路）+ 外置出口代理**：发给沙盒的令牌在加密时将受信任基础设施提供的 `sandbox_id` 绑定为关联数据（AAD）；代码无法读取明文，只有经过同一沙盒对应的外置出口代理才能验签解密并换回内部令牌，拷贝到其他沙盒或直连 AI 网关一律失效；
2. **最小权限 `tokenProfile` 策略**：如 `make-cached-preview` 仅允许访问 `backend`，严禁调用 `llm` 与 `mcp`；
3. **集中式文件作用域校验**：即使下游辅助函数查到用户同时拥有 `file_A` 与 `file_B`，集中权限层仍会拒绝持 `file_A` 令牌的 Agent 访问 `file_B`；
4. **默认出口控制**：仅允许向白名单域名发送带正文请求，其余公网域名仅限无正文的 `GET`/`HEAD`/`OPTIONS` 且 URL 不超过 10 KB。

## 文件说明

- `main.py`：包含令牌签发/绑定加密、外置出口代理、AI 网关与集中式权限引擎，以及 5 类攻击 + 2 类合法请求断言。
- `experiment.json`：实验元数据。
- `requirements.txt`：无第三方依赖（仅使用 Python 3 标准库）。

## 内网复现

在任意安装了 Python 3.9+ 的离线/内网环境中执行：

```bash
cd experiments/2026-12-02-sandbox-bound-agent-token
python3 main.py
```

若退出码为 `0` 且全部断言打印 `[PASS]`，说明全部防护逻辑验证通过。团队在容器或开发机上运行开源编码 Agent 与内部 MCP 网关时，可借鉴「沙盒不持有明文上游密钥 + 外置代理注入鉴权 + 出口正文白名单」思路，把防盗刷和防数据外泄落在沙盒之外。
