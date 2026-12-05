#!/usr/bin/env python3
"""Offline simulation of OpenAI mcpfs multi-server namespace projection & local search."""

from collections import Counter
from dataclasses import dataclass
import time
from urllib.parse import urlparse


RESERVED_TOP = {"search", "tools", "resources", "skills"}
MAX_PROJECTED_NODES = 262_144


@dataclass(frozen=True)
class McpEntry:
    kind: str  # "tool" | "resource" | "skill"
    name: str
    description: str
    uri: str = ""


@dataclass(frozen=True)
class ServerCatalog:
    name: str
    entries: tuple[McpEntry, ...]


def safe_server_dir(name: str) -> str:
    return f"~server-{name}" if name in RESERVED_TOP else name


def uri_to_rel_parts(uri: str) -> list[str]:
    parsed = urlparse(uri)
    parts = [parsed.scheme]
    if parsed.netloc:
        parts.append(parsed.netloc)
    for seg in parsed.path.split("/"):
        if seg:
            parts.append(seg)
    return parts


def build_mount_tree(servers: list[ServerCatalog]) -> tuple[dict[str, str], int]:
    """Project multiple MCP catalogs into merged mcpfs paths -> description."""
    paths: dict[str, str] = {}
    tool_counts = Counter(
        e.name for srv in servers for e in srv.entries if e.kind == "tool"
    )
    skill_counts = Counter(
        e.name for srv in servers for e in srv.entries if e.kind == "skill"
    )

    # Track resource paths to detect parent/child URI collisions (foo://a/b + foo://a/b/c)
    raw_resources: list[tuple[str, list[str], str]] = []
    for srv in servers:
        sdir = safe_server_dir(srv.name)
        for e in srv.entries:
            if e.kind == "tool":
                paths[f"{sdir}/tools/{e.name}"] = e.description
                merged = f"tools/{srv.name}:{e.name}" if tool_counts[e.name] > 1 else f"tools/{e.name}"
                paths[merged] = e.description
            elif e.kind == "skill":
                paths[f"{sdir}/skills/{e.name}/SKILL.md"] = e.description
                merged = (
                    f"skills/{srv.name}:{e.name}/SKILL.md"
                    if skill_counts[e.name] > 1
                    else f"skills/{e.name}/SKILL.md"
                )
                paths[merged] = e.description
            elif e.kind == "resource":
                parts = uri_to_rel_parts(e.uri)
                raw_resources.append((sdir, parts, e.description))

    all_res_prefixes = {
        tuple(parts[:i])
        for _, parts, _ in raw_resources
        for i in range(1, len(parts))
    }
    for sdir, parts, desc in raw_resources:
        key = tuple(parts)
        rel = "/".join(parts) + ("/~value" if key in all_res_prefixes else "")
        paths[f"{sdir}/resources/{rel}"] = desc
        paths[f"resources/{rel}"] = desc

    collisions_resolved = sum(1 for c in tool_counts.values() if c > 1) + sum(
        1 for c in skill_counts.values() if c > 1
    )
    return paths, collisions_resolved


def local_search(
    paths: dict[str, str],
    needle: str,
    scopes: tuple[str, ...] = ("tools/", "resources/", "skills/"),
) -> list[str]:
    q = needle.lower()
    hits = [
        p
        for p, desc in paths.items()
        if p.startswith(scopes) and (q in p.lower() or q in desc.lower())
    ]
    return sorted(hits)


def main() -> None:
    servers = [
        ServerCatalog(
            name="docs",
            entries=(
                McpEntry("tool", "search", "Search OpenAI API documentation with streaming support"),
                McpEntry("tool", "list_api_endpoints", "List public OpenAPI endpoints"),
                McpEntry("skill", "api-guide", "Reference guide for Responses API streaming"),
                McpEntry("resource", "root_doc", "Top-level docs index", uri="docs://guide/v1"),
                McpEntry("resource", "child_doc", "Streaming guide page", uri="docs://guide/v1/streaming"),
            ),
        ),
        ServerCatalog(
            name="local",
            entries=(
                McpEntry("tool", "search", "Local ripgrep code search over repository"),
                McpEntry("tool", "run_tests", "Run unit tests in local sandbox"),
                McpEntry("skill", "api-guide", "Internal team API conventions"),
                McpEntry("skill", "lint-rules", "Component library lint checklist"),
            ),
        ),
        ServerCatalog(
            name="tools",  # Reserved top-level name -> must become ~server-tools
            entries=(
                McpEntry("tool", "deploy_preview", "Create staging preview URL"),
            ),
        ),
    ]

    mount_paths, collisions = build_mount_tree(servers)
    assert len(mount_paths) <= MAX_PROJECTED_NODES, "Exceeded 262,144 node budget"

    # Check 1: Reserved server name prefix
    assert "~server-tools/tools/deploy_preview" in mount_paths
    print("[PASS] Reserved server name 'tools' safely prefixed to '~server-tools/'.")

    # Check 2: Merged collision prefixing for tools and skills
    assert "tools/docs:search" in mount_paths and "tools/local:search" in mount_paths
    assert "tools/list_api_endpoints" in mount_paths
    assert "skills/docs:api-guide/SKILL.md" in mount_paths and "skills/local:api-guide/SKILL.md" in mount_paths
    print("[PASS] Multi-server tool & skill collisions resolved with 'server:name' prefix.")

    # Check 3: Parent/child resource URI mapping -> ~value
    assert "resources/docs/guide/v1/~value" in mount_paths
    assert "resources/docs/guide/v1/streaming" in mount_paths
    print("[PASS] Parent/child resource URI collision mapped cleanly to '~value'.")

    # Check 4: Zero-RPC local snapshot search benchmark
    queries = [
        ("streaming", ("tools/", "resources/", "skills/")),
        ("OpenAPI", ("tools/",)),
        ("lint", ("skills/",)),
    ]
    t0 = time.perf_counter()
    total_hits = 0
    for q, scopes in queries:
        hits = local_search(mount_paths, q, scopes)
        total_hits += len(hits)
        assert len(hits) >= 1, f"Expected hits for {q}"
    avg_ms = (time.perf_counter() - t0) * 1000.0 / len(queries)
    print("[PASS] Local snapshot search returned expected merged paths with 0 MCP RPCs.")

    print(f"METRIC: projected_paths = {len(mount_paths)} nodes")
    print(f"METRIC: collisions_resolved = {collisions} namespaces")
    print(f"METRIC: local_search_latency = {avg_ms:.3f} ms")
    print(f"METRIC: search_mcp_rpcs = 0 calls")
    print(
        f"RESULT: 投影 {len(mount_paths)} 个路径节点，自动消解 {collisions} 组多服命名冲突与父子资源碰撞，"
        f"本地快照检索均值 {avg_ms:.3f} ms（0 次 MCP 网络请求）。"
    )


if __name__ == "__main__":
    main()
