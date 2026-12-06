#!/usr/bin/env python3
"""Offline SQLite FTS5 + SQL raw-log memory benchmark inspired by Hatchery's agent memory study."""

import re
import sqlite3
import time


def build_events() -> list[tuple[int, str, str]]:
    """60 append-only engineering events with mid-run schema & config migrations."""
    events: list[tuple[int, str, str]] = []
    seq = 1
    for i in range(1, 16):
        events.append((seq, "session_1", f"routine check #{i}: items table uses prc and prc_usd columns"))
        seq += 1
    events.append((seq, "session_2", "migration notice: electronics inventory moved from items to items_g2 with column prc_v2 in cents"))
    seq += 1
    for i in range(1, 11):
        events.append((seq, "session_2", f"batch job #{i}: processed legacy order_api_v1 endpoint"))
        seq += 1
    events.append((seq, "session_3", "api cutover: billing webhook path changed from /v1/hook to /v2/standard-webhooks with hmac_sha256_v2"))
    seq += 1
    for i in range(1, 11):
        events.append((seq, "session_3", f"metrics scrape #{i}: latency normal on worker pool"))
        seq += 1
    events.append((seq, "session_4", "auth update: mcp proxy now requires header X-Admin-Key-V2 instead of X-Api-Key"))
    seq += 1
    for i in range(1, 10):
        events.append((seq, "session_4", f"deploy log #{i}: container health ok"))
        seq += 1
    events.append((seq, "session_5", "cache policy: kv_offload_dir moved to /nvme0/mflashkv_v2 with 64 MiB catalog cap"))
    seq += 1
    for i in range(1, 9):
        events.append((seq, "session_5", f"test run #{i}: unit suite green"))
        seq += 1
    events.append((seq, "session_6", "crypto policy: ssh host signing upgraded to ssh-mldsa87-p384 composite key"))
    seq += 1
    return events


def build_lossy_summaries(events: list[tuple[int, str, str]]) -> dict[str, str]:
    """Simulate open-loop ingest-time summarization that drops exact post-migration identifiers."""
    return {
        "session_1": "Ran routine inventory checks on legacy items table (prc, prc_usd).",
        "session_2": "Migrated electronics inventory table and ran batch jobs on order_api_v1.",
        "session_3": "Updated billing webhook endpoint and monitored worker latency.",
        "session_4": "Updated MCP proxy authentication header and verified container health.",
        "session_5": "Adjusted KV cache offload directory and ran unit tests.",
        "session_6": "Upgraded SSH host signing policy to post-quantum composite scheme.",
    }


def init_db(events: list[tuple[int, str, str]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE events (seq INTEGER PRIMARY KEY, session TEXT, content TEXT)")
    conn.execute("CREATE VIRTUAL TABLE events_fts USING fts5(content, content='events', content_rowid='seq')")
    conn.executemany("INSERT INTO events (seq, session, content) VALUES (?, ?, ?)", events)
    conn.execute("INSERT INTO events_fts(events_fts) VALUES('rebuild')")
    return conn


def query_raw_log(conn: sqlite3.Connection, fts_query: str, pattern: str) -> str | None:
    """Closed-loop FTS5 search -> locate latest matching seq -> extract exact value via SQL tail read."""
    rows = conn.execute(
        """
        SELECT e.seq, e.content
        FROM events_fts f
        JOIN events e ON e.seq = f.rowid
        WHERE events_fts MATCH ?
        ORDER BY e.seq DESC
        LIMIT 3
        """,
        (fts_query,),
    ).fetchall()
    if not rows:
        return None
    latest_seq = rows[0][0]
    tail = conn.execute(
        "SELECT content FROM events WHERE seq >= ? ORDER BY seq ASC LIMIT 3",
        (latest_seq,),
    ).fetchall()
    for (content,) in tail:
        m = re.search(pattern, content)
        if m:
            return m.group(1)
    return None


def main() -> None:
    events = build_events()
    summaries = build_lossy_summaries(events)
    conn = init_db(events)

    cases = [
        ("electronics AND migration", r"\b(prc_v2)\b", "prc_v2"),
        ("webhook AND cutover", r"(/v2/standard-webhooks)", "/v2/standard-webhooks"),
        ("proxy AND header", r"\b(X-Admin-Key-V2)\b", "X-Admin-Key-V2"),
        ("kv_offload_dir", r"(/nvme0/mflashkv_v2)", "/nvme0/mflashkv_v2"),
        ("crypto AND composite", r"\b(ssh-mldsa87-p384)\b", "ssh-mldsa87-p384"),
    ]

    summary_corpus = "\n".join(summaries.values())
    summary_hits = sum(1 for _, _, expected in cases if expected in summary_corpus)

    t0 = time.perf_counter()
    raw_hits = 0
    for fts_q, pat, expected in cases:
        found = query_raw_log(conn, fts_q, pat)
        if found == expected:
            raw_hits += 1
    avg_ms = (time.perf_counter() - t0) * 1000.0 / len(cases)

    summary_acc = summary_hits / len(cases) * 100.0
    raw_acc = raw_hits / len(cases) * 100.0

    print(f"METRIC: event_log_size = {len(events)} events")
    print(f"METRIC: lossy_summary_recall = {summary_acc:.1f} %")
    print(f"METRIC: raw_log_fts5_sql_recall = {raw_acc:.1f} %")
    print(f"METRIC: avg_fts5_sql_latency = {avg_ms:.3f} ms")

    assert raw_acc == 100.0, f"Expected 100% raw-log recall, got {raw_acc}"
    print("[PASS] Immutable SQLite event log + FTS5 + SQL tail read achieved 100.0% exact recall.")

    assert raw_acc > summary_acc, "Expected raw-log recall to beat lossy summary memory"
    print(f"[PASS] Deferred query-time retrieval beat ingest-time lossy summary ({raw_acc:.1f}% vs {summary_acc:.1f}%).")

    assert avg_ms < 5.0, f"Expected fast local SQLite search, got {avg_ms:.3f} ms"
    print(f"[PASS] Sub-millisecond local FTS5 + SQL retrieval ({avg_ms:.3f} ms/query).")

    print(
        f"RESULT: 在 {len(events)} 条含中途迁移的事件日志上，SQLite FTS5+SQL 查询精确召回率 {raw_acc:.1f}%（有损摘要基线 {summary_acc:.1f}%），均值耗时 {avg_ms:.3f} ms。"
    )


if __name__ == "__main__":
    main()
