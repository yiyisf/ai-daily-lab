#!/usr/bin/env python3
"""Offline reproduction of the two security fixes in modelcontextprotocol/servers v2.9.0:
1. GHSA-rppc-7pwm-qf4p: O(N^2) 1 KiB full-buffer rescan vs O(N) 64 KiB single-pass scan
   in read_text_file(head=3) on a large file with no line breaks.
2. GHSA-3vc8-qc33-7g2j: Credential redaction for ext:: helper remotes and
   scheme-relative URLs (//user:token@host/repo.git) in mcp-server-git.
Uses Python 3 standard library only.
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

FILE_SIZE_BYTES = 1024 * 1024  # 1 MiB file with no line breaks (fast <0.5s demo)
HEAD_LINES = 3

URL_CRED_RE = re.compile(r"^(https?|ssh|git|ftp)://([^/@\s]+)@(.+)$", re.I)
TRANSPORT_HELPER_RE = re.compile(r"^([a-zA-Z0-9+.-]+)::(.+)$")


def read_head_naive_quadratic(path: Path, max_lines: int) -> tuple[str, int]:
    """Vulnerable O(N^2) behavior: reads 1 KiB at a time and rescans entire buffer."""
    buf = ""
    bytes_scanned = 0
    with open(path, "r", encoding="utf-8") as f:
        while True:
            chunk = f.read(1024)
            if not chunk:
                break
            buf += chunk
            # Bug: rescans entire accumulated buffer for line breaks on every 1 KiB read
            bytes_scanned += len(buf)
            if buf.count("\n") >= max_lines:
                break
    return "\n".join(buf.splitlines()[:max_lines]), bytes_scanned


def read_head_fixed_linear(path: Path, max_lines: int) -> tuple[str, int]:
    """Fixed O(N) behavior: reads 64 KiB chunks and scans each chunk only once."""
    parts: list[str] = []
    newlines = 0
    bytes_scanned = 0
    with open(path, "r", encoding="utf-8") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            bytes_scanned += len(chunk)
            newlines += chunk.count("\n")
            parts.append(chunk)
            if newlines >= max_lines:
                break
    return "\n".join("".join(parts).splitlines()[:max_lines]), bytes_scanned


def redact_remote_old(remote: str) -> str:
    """Vulnerable redaction: only matches explicit scheme://user:pass@host URLs."""
    m = URL_CRED_RE.match(remote)
    if m:
        return f"{m.group(1)}://<redacted>@{m.group(3)}"
    return remote


def redact_remote_fixed(remote: str) -> str:
    """Fixed redaction matching mcp-server-git 2026.12.18 (GHSA-3vc8-qc33-7g2j)."""
    m_helper = TRANSPORT_HELPER_RE.match(remote)
    if m_helper:
        transport, rest = m_helper.group(1), m_helper.group(2)
        if URL_CRED_RE.match(rest):
            return f"{transport}::{redact_remote_fixed(rest)}"
        return f"{transport}::<redacted>"

    if remote.startswith("//"):
        parsed = urlsplit("https:" + remote)
        if parsed.username or parsed.password:
            host = parsed.hostname or ""
            if parsed.port:
                host = f"{host}:{parsed.port}"
            redacted = urlunsplit(("", f"<redacted>@{host}", parsed.path, parsed.query, parsed.fragment))
            return redacted
        return remote

    m_url = URL_CRED_RE.match(remote)
    if m_url:
        return f"{m_url.group(1)}://<redacted>@{m_url.group(3)}"
    return remote


def main() -> None:
    # Part 1: O(N^2) vs O(N) read_text_file(head=3) on a 1 MiB no-newline file
    with tempfile.TemporaryDirectory(prefix="mcp_v290_bench_") as tmpdir:
        test_file = Path(tmpdir) / "minified.txt"
        test_file.write_text("a" * FILE_SIZE_BYTES, encoding="utf-8")

        t0 = time.perf_counter()
        out_old, scanned_old = read_head_naive_quadratic(test_file, HEAD_LINES)
        ms_old = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        out_new, scanned_new = read_head_fixed_linear(test_file, HEAD_LINES)
        ms_new = (time.perf_counter() - t1) * 1000.0

    scan_ratio = scanned_old / scanned_new
    speedup = ms_old / max(ms_new, 0.001)

    # Part 2: Git remote credential redaction test cases
    secret_cases = [
        ("https://alice:ghp_SECRET123@github.com/org/repo.git", "ghp_SECRET123"),
        ("ext::ssh -i /keys/id -o SendEnv=TOK_SECRET456 git@host repo", "TOK_SECRET456"),
        ("//bot:pat_SECRET789@git.internal.corp/team/app.git", "pat_SECRET789"),
        ("fd::helper --token=FD_SECRET000", "FD_SECRET000"),
    ]
    old_leaks = sum(1 for raw, secret in secret_cases if secret in redact_remote_old(raw))
    new_leaks = sum(1 for raw, secret in secret_cases if secret in redact_remote_fixed(raw))
    old_block_pct = 100.0 * (len(secret_cases) - old_leaks) / len(secret_cases)
    new_block_pct = 100.0 * (len(secret_cases) - new_leaks) / len(secret_cases)

    checks = [
        (
            "输出一致性：单遍 64 KiB 扫描与旧版返回完全一致的文本内容",
            out_old == out_new and len(out_new) == FILE_SIZE_BYTES,
        ),
        (
            "消除二次方扫描：1 MiB 无换行文件扫描字节数降低超 500 倍且速度大幅提升",
            scan_ratio > 500.0 and speedup > 5.0,
        ),
        (
            "凭据脱敏修复：ext:: 与协议相对 URL 凭据拦截率由 25% 提升至 100%",
            old_leaks == 3 and new_leaks == 0,
        ),
    ]

    failed = 0
    for desc, ok in checks:
        print(f"{'[PASS]' if ok else '[FAIL]'} {desc}")
        if not ok:
            failed += 1

    print(f"METRIC: 旧版 O(N^2) 扫描耗时 = {ms_old:.2f} ms")
    print(f"METRIC: 新版 O(N) 单遍耗时 = {ms_new:.2f} ms")
    print(f"METRIC: 扫描字节数压缩倍数 = {scan_ratio:.1f} x")
    print(f"METRIC: 旧版凭据拦截率 = {old_block_pct:.1f} %")
    print(f"METRIC: 新版凭据拦截率 = {new_block_pct:.1f} %")
    print(
        f"RESULT: 1 MiB 无换行文件扫描量压缩 {scan_ratio:.1f} 倍（{ms_old:.1f} ms -> {ms_new:.2f} ms），"
        f"Git 远端凭据拦截率由 {old_block_pct:.0f}% 提升至 {new_block_pct:.0f}%。"
    )

    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
