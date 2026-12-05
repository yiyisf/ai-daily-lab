# 类 mcpfs 多 MCP 服务文件系统映射与零 RPC 本地检索

## 背景

OpenAI 开源的 `mcpfs` 将一个或多个 MCP 服务器以只读方式挂载为 Linux 文件系统（FUSE 或 QEMU virtio-fs）：资源与技能以普通文件呈现，工具映射为可执行脚本，并提供读取本地目录快照的 `search` 命令（无需发起 MCP 网络请求）。

本实验用纯 Python 标准库复现 `mcpfs` 文档中定义的 4 项核心路径与检索规则：

1. **保留名避让**：若服务器名为 `search`、`tools`、`resources`、`skills`，顶层目录自动加 `~server-` 前缀。
2. **多服合并冲突消解**：合并视图 `tools/` 中唯一工具保留原名，同名工具（如 `docs` 与 `local` 均有 `search`）自动映射为 `tools/docs:search` 与 `tools/local:search`。
3. **父子资源并存**：当 `foo://a/b` 与 `foo://a/b/c` 同时存在时，父资源正文落到 `resources/foo/a/b/~value`。
4. **零 RPC 本地检索**：对挂载时缓存的目录快照执行不区分大小写的子串匹配，并校验节点数上限。

## 内网复现

本实验仅使用 Python 3.10+ 标准库，无需联网、无需 Linux FUSE 权限、无需安装第三方包：

```bash
cd experiments/2026-12-05-mcpfs-catalog-router
python3 main.py
```

## 预期输出

- 4 项 `mcpfs` 命名空间与安全约束检查全部 `[PASS]`。
- 输出合并节点总数、冲突消解数量以及本地快照检索平均耗时（毫秒级，0 次 MCP 网络调用）。
