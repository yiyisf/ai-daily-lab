#!/usr/bin/env python3
"""Offline prompt-cache TTL pause-cost & adaptive keep-alive simulator.

Models the economics documented in Requesty's Dec 2026 production study
('Claude 5-minute prompt cache vs GPT 30-minute cache: the cost of pauses'):
  - Input base price: $2.00 / 1M tokens
  - Cache read multiplier: 0.05x
  - Default cache write multiplier (5m or 30m TTL): 1.25x
  - Extended 1-hour cache write multiplier: 2.00x
"""

from __future__ import annotations

import random
from dataclasses import dataclass

INPUT_PRICE_PER_TOKEN = 2.0 / 1_000_000.0
READ_MULT = 0.05
WRITE_MULT_DEFAULT = 1.25
WRITE_MULT_1H = 2.00


@dataclass(frozen=True)
class Turn:
    new_tokens: int
    gap_minutes_before: float  # idle gap since previous turn (0.0 for turn 0)


def generate_sessions(seed: int = 20261201, count: int = 200) -> list[list[Turn]]:
    """Generate a realistic mix matching production stats (~76% short sessions, ~24% deep sessions)."""
    rng = random.Random(seed)
    sessions: list[list[Turn]] = []
    for i in range(count):
        is_deep = i >= int(count * 0.76)
        n_turns = rng.randint(18, 45) if is_deep else rng.randint(2, 6)
        turns: list[Turn] = []
        for t in range(n_turns):
            if t == 0:
                new_tok = rng.randint(18_000, 32_000)  # system prompt + tools + repo context
                gap = 0.0
            else:
                new_tok = rng.randint(2_000, 5_000)  # tool output + diff + user prompt
                r = rng.random()
                if is_deep and r < 0.055:
                    # Human code review / coffee break (6 to 28 minutes)
                    gap = rng.uniform(6.0, 28.0)
                elif is_deep and r < 0.075:
                    # Longer meeting / lunch break (35 to 90 minutes)
                    gap = rng.uniform(35.0, 90.0)
                else:
                    # Active agent loop (seconds)
                    gap = rng.uniform(0.1, 0.8)
            turns.append(Turn(new_tokens=new_tok, gap_minutes_before=gap))
        sessions.append(turns)
    return sessions


def simulate_strategy(
    sessions: list[list[Turn]],
    *,
    ttl_minutes: float,
    write_mult: float,
    adaptive_keepalive: bool = False,
) -> dict[str, float]:
    total_cost = 0.0
    pause_rebuild_cost = 0.0
    keepalive_cost = 0.0

    for turns in sessions:
        prefix_tokens = 0
        for idx, turn in enumerate(turns):
            if idx == 0:
                total_cost += turn.new_tokens * INPUT_PRICE_PER_TOKEN * write_mult
                prefix_tokens = turn.new_tokens
                continue

            gap = turn.gap_minutes_before
            # Adaptive keep-alive pings at 4.5-min intervals on deep threads (turn >= 6), capped at 4 pings (~22.5m coverage)
            effective_ttl = ttl_minutes
            if adaptive_keepalive and idx >= 6 and gap > 4.5:
                max_pings = 4
                pings_needed = int(gap // 4.5)
                if pings_needed <= max_pings:
                    # Keep-alive keeps the cache warm across the pause
                    ping_spend = pings_needed * prefix_tokens * INPUT_PRICE_PER_TOKEN * READ_MULT
                    keepalive_cost += ping_spend
                    total_cost += ping_spend
                    effective_ttl = max_pings * 4.5 + ttl_minutes
                else:
                    # Pause exceeded cap -> paid terminal pings and still missed
                    ping_spend = max_pings * prefix_tokens * INPUT_PRICE_PER_TOKEN * READ_MULT
                    keepalive_cost += ping_spend
                    total_cost += ping_spend

            if gap <= effective_ttl:
                # Warm cache hit: read prefix at 0.05x, write new tokens at write_mult
                total_cost += prefix_tokens * INPUT_PRICE_PER_TOKEN * READ_MULT
                total_cost += turn.new_tokens * INPUT_PRICE_PER_TOKEN * write_mult
            else:
                # Cache miss: pay full write_mult on entire prefix + new tokens
                rebuild_extra = prefix_tokens * INPUT_PRICE_PER_TOKEN * (write_mult - READ_MULT)
                pause_rebuild_cost += rebuild_extra
                total_cost += (prefix_tokens + turn.new_tokens) * INPUT_PRICE_PER_TOKEN * write_mult

            prefix_tokens += turn.new_tokens

        # Terminal idle pings on deep sessions after user finishes (models real-world tail waste)
        if adaptive_keepalive and len(turns) >= 6:
            tail_pings = 4
            tail_spend = tail_pings * prefix_tokens * INPUT_PRICE_PER_TOKEN * READ_MULT
            keepalive_cost += tail_spend
            total_cost += tail_spend

    return {
        "total_cost": total_cost,
        "pause_rebuild_cost": pause_rebuild_cost,
        "pause_share_pct": (pause_rebuild_cost / total_cost) * 100.0,
        "keepalive_cost": keepalive_cost,
    }


def main() -> None:
    sessions = generate_sessions()

    res_5m = simulate_strategy(sessions, ttl_minutes=5.0, write_mult=WRITE_MULT_DEFAULT)
    res_1h = simulate_strategy(sessions, ttl_minutes=60.0, write_mult=WRITE_MULT_1H)
    res_ka = simulate_strategy(sessions, ttl_minutes=5.0, write_mult=WRITE_MULT_DEFAULT, adaptive_keepalive=True)
    res_30m = simulate_strategy(sessions, ttl_minutes=30.0, write_mult=WRITE_MULT_DEFAULT)

    assert res_5m["pause_share_pct"] > res_30m["pause_share_pct"] + 15.0, "5m TTL should lose far more to pauses than 30m TTL"
    print(
        f"[PASS] 5 分钟默认缓存停顿重建占总账单 {res_5m['pause_share_pct']:.1f}%，"
        f"显著高于 30 分钟默认缓存的 {res_30m['pause_share_pct']:.1f}%"
    )

    assert res_1h["total_cost"] > res_5m["total_cost"], "Blanket 1h 2.0x write should cost more than 5m default on mixed traffic"
    print(
        f"[PASS] 盲目全程开启 1 小时缓存（2.0x 写入）总账单 ${res_1h['total_cost']:.2f}，"
        f"高于 5 分钟默认的 ${res_5m['total_cost']:.2f}，印证短会话溢价反噬"
    )

    ka_net_saving_pct = (res_5m["total_cost"] - res_ka["total_cost"]) / res_5m["total_cost"] * 100.0
    assert res_ka["total_cost"] < res_5m["total_cost"] and ka_net_saving_pct > 5.0, "Adaptive keep-alive must yield >5% net savings"
    print(
        f"[PASS] 深会话自适应保活（turn>=6, max_tokens=0）即便计入尾部无效 ping，"
        f"仍将 5 分钟缓存净账单从 ${res_5m['total_cost']:.2f} 降至 ${res_ka['total_cost']:.2f}（净省 {ka_net_saving_pct:.1f}%）"
    )

    print(f"METRIC: 5分钟默认总账单 = {res_5m['total_cost']:.2f} USD")
    print(f"METRIC: 全程1小时总账单 = {res_1h['total_cost']:.2f} USD")
    print(f"METRIC: 5分钟自适应保活总账单 = {res_ka['total_cost']:.2f} USD")
    print(f"METRIC: 30分钟默认总账单 = {res_30m['total_cost']:.2f} USD")
    print(f"METRIC: 5分钟停顿重建占比 = {res_5m['pause_share_pct']:.1f} %")
    print(f"METRIC: 30分钟停顿重建占比 = {res_30m['pause_share_pct']:.1f} %")
    print(f"METRIC: 自适应保活净节省 = {ka_net_saving_pct:.1f} %")
    print(
        f"RESULT: 相同单价下 5 分钟缓存停顿重建占比达 {res_5m['pause_share_pct']:.1f}%（30 分钟仅 {res_30m['pause_share_pct']:.1f}%），"
        f"盲开 1 小时缓存反而更贵，深会话自适应保活可净省 {ka_net_saving_pct:.1f}%"
    )


if __name__ == "__main__":
    main()
