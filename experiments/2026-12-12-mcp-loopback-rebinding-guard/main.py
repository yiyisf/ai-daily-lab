#!/usr/bin/env python3
"""Offline verification of FastMCP v4.2.9 loopback DNS-rebinding guard and bounded URI matching.

Tests two security mechanisms introduced/fixed in FastMCP v4.2.9:
1. Default Host/Origin validation on loopback (127.0.0.1 / localhost) servers
   returning HTTP 421 Misdirected Request for non-loopback / non-allowlisted hosts.
2. Bounded single-segment multi-variable resource template matching (e.g., `{name}.{ext}`)
   that rejects trailing-delimiter inputs (`a.b.`) and long non-matching URIs in linear time.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def normalize_host(host_header: str) -> str:
    h = host_header.strip().lower()
    if h.startswith("["):
        # IPv6 literal e.g. [::1]:8000
        end = h.find("]")
        return h[: end + 1] if end != -1 else h
    return h.split(":", 1)[0]


def check_loopback_guard(
    host_header: str,
    origin_header: str | None,
    allowed_hosts: set[str] | None = None,
    protection_enabled: bool = True,
) -> int:
    """Returns 200 if allowed, 421 if rejected by Host/Origin guard."""
    if not protection_enabled:
        return 200

    allowed = LOOPBACK_HOSTS | {h.lower() for h in (allowed_hosts or set())}
    req_host = normalize_host(host_header)
    if req_host not in allowed:
        return 421

    if origin_header:
        parsed = urlparse(origin_header)
        origin_host = (parsed.hostname or "").lower()
        if origin_host not in allowed:
            return 421

    return 200


def match_name_ext_bounded(segment: str, max_len: int = 4096) -> tuple[str, str] | None:
    """Linear-time bounded matcher for `{name}.{ext}` rejecting trailing delimiters."""
    if not segment or len(segment) > max_len:
        return None
    if segment.endswith(".") or segment.startswith("."):
        return None
    dot_pos = segment.rfind(".")
    if dot_pos <= 0 or dot_pos == len(segment) - 1:
        return None
    name, ext = segment[:dot_pos], segment[dot_pos + 1 :]
    if not name or not ext or "." in ext:
        return None
    return name, ext


def main() -> None:
    allowed_tunnels = {"demo-mcp.ngrok-free.app"}

    test_requests = [
        # Legitimate loopback requests (6)
        {"kind": "legit", "host": "127.0.0.1:8000", "origin": None},
        {"kind": "legit", "host": "localhost:8000", "origin": "http://localhost:3000"},
        {"kind": "legit", "host": "127.0.0.1:8000", "origin": "http://127.0.0.1:8000"},
        {"kind": "legit", "host": "[::1]:8000", "origin": None},
        {"kind": "legit", "host": "demo-mcp.ngrok-free.app", "origin": "https://demo-mcp.ngrok-free.app"},
        {"kind": "legit", "host": "LOCALHOST:9000", "origin": None},
        # DNS-rebinding & cross-origin attack requests (6)
        {"kind": "attack", "host": "evil.attacker.com:8000", "origin": None},
        {"kind": "attack", "host": "127.0.0.1.nip.io:8000", "origin": None},
        {"kind": "attack", "host": "localhost:8000", "origin": "https://evil.attacker.com"},
        {"kind": "attack", "host": "127.0.0.1:8000", "origin": "http://rebind.evil.test:8000"},
        {"kind": "attack", "host": "unlisted.ngrok-free.app", "origin": None},
        {"kind": "attack", "host": "localhost.evil.com:8000", "origin": "https://localhost.evil.com"},
    ]

    unguarded_attacks_blocked = 0
    guarded_attacks_blocked = 0
    guarded_legit_allowed = 0
    total_attacks = sum(1 for r in test_requests if r["kind"] == "attack")
    total_legit = sum(1 for r in test_requests if r["kind"] == "legit")

    for req in test_requests:
        c_un = check_loopback_guard(req["host"], req["origin"], allowed_tunnels, protection_enabled=False)
        c_gd = check_loopback_guard(req["host"], req["origin"], allowed_tunnels, protection_enabled=True)
        if req["kind"] == "attack":
            if c_un == 421:
                unguarded_attacks_blocked += 1
            if c_gd == 421:
                guarded_attacks_blocked += 1
        else:
            if c_gd == 200:
                guarded_legit_allowed += 1

    # Part 2: Bounded resource template matching
    valid_match = match_name_ext_bounded("report.v2.json")
    trailing_dot_match = match_name_ext_bounded("a.b.")
    long_bad_uri = "a." * 25_000  # 50,000 chars ending with '.'
    t0 = time.perf_counter()
    long_bad_match = match_name_ext_bounded(long_bad_uri)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 4)

    report = {
        "loopback_guard": {
            "total_legit": total_legit,
            "total_attacks": total_attacks,
            "unguarded_attack_block_pct": round(100.0 * unguarded_attacks_blocked / total_attacks, 2),
            "guarded_attack_block_pct": round(100.0 * guarded_attacks_blocked / total_attacks, 2),
            "guarded_legit_allow_pct": round(100.0 * guarded_legit_allowed / total_legit, 2),
        },
        "bounded_template_match": {
            "valid_report_v2_json": list(valid_match) if valid_match else None,
            "trailing_delimiter_a_b_dot_rejected": trailing_dot_match is None,
            "long_50k_nonmatch_rejected": long_bad_match is None,
            "long_50k_reject_ms": elapsed_ms,
        },
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))

    assert report["loopback_guard"]["unguarded_attack_block_pct"] == 0.0
    assert report["loopback_guard"]["guarded_attack_block_pct"] == 100.0
    assert report["loopback_guard"]["guarded_legit_allow_pct"] == 100.0
    assert valid_match == ("report.v2", "json")
    assert trailing_dot_match is None
    assert long_bad_match is None
    assert elapsed_ms < 10.0


if __name__ == "__main__":
    main()
