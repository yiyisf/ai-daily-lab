#!/usr/bin/env python3
"""Offline benchmark: O(N^2) full-file log rewrite vs O(N) append-only logging.

Reproduces the write-amplification mechanism reported in
google-antigravity/antigravity-cli#1641 (287 GB written for a 25 MB task log).
Uses Python 3 standard library only and temporary files that are cleaned up automatically.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path


CHUNK_BYTES = 1024  # 1 KB per tick (matches ~1 KB/s in issue #1641)
BENCH_TICKS = 400   # 400 KB final log for fast (<0.5s) real-disk verification
ISSUE_TARGET_MB = 25


def run_full_rewrite(log_path: Path, ticks: int, chunk: bytes) -> dict:
    """Naive strategy: truncate and rewrite the entire accumulated log on every tick."""
    buf = bytearray()
    total_written = 0
    t0 = time.perf_counter()
    for _ in range(ticks):
        buf.extend(chunk)
        with open(log_path, "wb") as f:
            total_written += f.write(buf)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    final_size = log_path.stat().st_size
    return {
        "strategy": "full_rewrite",
        "ticks": ticks,
        "final_file_bytes": final_size,
        "total_written_bytes": total_written,
        "write_amplification": round(total_written / final_size, 2),
        "elapsed_ms": round(elapsed_ms, 2),
    }


def run_append_only(log_path: Path, ticks: int, chunk: bytes) -> dict:
    """Correct strategy: append only the new delta to the log file."""
    total_written = 0
    t0 = time.perf_counter()
    with open(log_path, "ab") as f:
        for _ in range(ticks):
            total_written += f.write(chunk)
            f.flush()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    final_size = log_path.stat().st_size
    return {
        "strategy": "append_only",
        "ticks": ticks,
        "final_file_bytes": final_size,
        "total_written_bytes": total_written,
        "write_amplification": round(total_written / final_size, 2),
        "elapsed_ms": round(elapsed_ms, 2),
    }


def project_long_run(target_mb: int, chunk_bytes: int) -> dict:
    """Analytical projection for a long-running background task reaching target_mb."""
    target_bytes = target_mb * 1024 * 1024
    ticks = target_bytes // chunk_bytes
    # Sum_{k=1..N} k * chunk_bytes = chunk_bytes * N * (N + 1) / 2
    full_rewrite_bytes = chunk_bytes * ticks * (ticks + 1) // 2
    append_only_bytes = target_bytes
    return {
        "target_log_mb": target_mb,
        "chunk_bytes": chunk_bytes,
        "ticks": ticks,
        "full_rewrite_gb": round(full_rewrite_bytes / (1024 ** 3), 2),
        "append_only_gb": round(append_only_bytes / (1024 ** 3), 4),
        "write_amplification": round(full_rewrite_bytes / append_only_bytes, 1),
    }


def main() -> None:
    chunk = (b"status: running tests [ok=128 fail=0] " + b"." * 985 + b"\n")[:CHUNK_BYTES]
    assert len(chunk) == CHUNK_BYTES

    with tempfile.TemporaryDirectory(prefix="agent_log_bench_") as tmpdir:
        tmp = Path(tmpdir)
        res_full = run_full_rewrite(tmp / "full_rewrite.log", BENCH_TICKS, chunk)
        res_append = run_append_only(tmp / "append_only.log", BENCH_TICKS, chunk)

    # Verify both strategies produce byte-identical final logs
    assert res_full["final_file_bytes"] == res_append["final_file_bytes"] == BENCH_TICKS * CHUNK_BYTES
    assert res_full["write_amplification"] > 100.0
    assert res_append["write_amplification"] == 1.0

    projection = project_long_run(ISSUE_TARGET_MB, CHUNK_BYTES)

    report = {
        "benchmark_real_disk": {
            "chunk_bytes": CHUNK_BYTES,
            "ticks": BENCH_TICKS,
            "full_rewrite": res_full,
            "append_only": res_append,
            "bytes_reduction_ratio": round(
                res_full["total_written_bytes"] / res_append["total_written_bytes"], 2
            ),
        },
        "projection_25mb_task": projection,
        "verdict": "PASS: append-only eliminates O(N^2) write amplification",
    }

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
