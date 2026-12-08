#!/usr/bin/env python3
"""Offline simulation of prompt-cache-aware multi-model routing for coding agents.

Compares three routing strategies across 200 simulated 20-turn coding sessions:
1. frontier_only: single frontier model owns every turn.
2. naive_per_turn_router: switches between fast and frontier models per turn,
   invalidating the prefix KV cache on every model switch.
3. fusion_cache_aware_cascade: keeps a fast root model owning the full prefix
   (preserving ~95% cache hit rate) and invokes a stateless frontier critic/patch
   only on hard turns using a compact diff/snippet window.
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass

# Pricing in USD per 1M tokens (representative 2026 API ratios: 10x cache discount)
FRONTIER_UNCACHED_IN = 3.00
FRONTIER_CACHED_IN = 0.30
FRONTIER_OUT = 15.00

FAST_UNCACHED_IN = 0.40
FAST_CACHED_IN = 0.04
FAST_OUT = 2.00

NUM_SESSIONS = 200
TURNS_PER_SESSION = 20
INITIAL_PREFIX_TOKENS = 2_500
TURN_DELTA_TOKENS = 1_200
OUTPUT_TOKENS = 450
HARD_TURN_PROB = 0.30
COMPACT_ESCALATION_TOKENS = 2_200  # Focused diff + error context for stateless critic


@dataclass
class StrategyStats:
    total_cost_usd: float = 0.0
    total_input_tokens: int = 0
    cached_input_tokens: int = 0
    model_switches: int = 0
    turns_passed: int = 0
    total_turns: int = 0

    def summary(self) -> dict[str, float]:
        cache_hit_pct = (
            100.0 * self.cached_input_tokens / self.total_input_tokens
            if self.total_input_tokens
            else 0.0
        )
        avg_cost_per_session = self.total_cost_usd / NUM_SESSIONS
        pass_rate_pct = 100.0 * self.turns_passed / self.total_turns
        switch_rate_pct = 100.0 * self.model_switches / self.total_turns
        return {
            "avg_cost_per_session_usd": round(avg_cost_per_session, 4),
            "cache_hit_rate_pct": round(cache_hit_pct, 2),
            "model_switch_rate_pct": round(switch_rate_pct, 2),
            "turn_pass_rate_pct": round(pass_rate_pct, 2),
        }


def token_cost(uncached_in: int, cached_in: int, out: int, is_frontier: bool) -> float:
    if is_frontier:
        return (
            uncached_in * FRONTIER_UNCACHED_IN
            + cached_in * FRONTIER_CACHED_IN
            + out * FRONTIER_OUT
        ) / 1_000_000.0
    return (
        uncached_in * FAST_UNCACHED_IN
        + cached_in * FAST_CACHED_IN
        + out * FAST_OUT
    ) / 1_000_000.0


def run_simulation(seed: int = 20261208) -> dict[str, dict[str, float]]:
    rng = random.Random(seed)
    stats = {
        "frontier_only": StrategyStats(),
        "naive_per_turn_router": StrategyStats(),
        "fusion_cache_aware_cascade": StrategyStats(),
    }

    for _ in range(NUM_SESSIONS):
        # Generate shared workload trace for fair apples-to-apples comparison
        hard_flags = [rng.random() < HARD_TURN_PROB for _ in range(TURNS_PER_SESSION)]
        # Pre-draw quality rolls for each turn
        frontier_rolls = [rng.random() for _ in range(TURNS_PER_SESSION)]
        fast_rolls = [rng.random() for _ in range(TURNS_PER_SESSION)]

        # 1. Frontier-only baseline
        prefix = INITIAL_PREFIX_TOKENS
        s_front = stats["frontier_only"]
        for t in range(TURNS_PER_SESSION):
            is_hard = hard_flags[t]
            cached = 0 if t == 0 else prefix
            uncached = prefix if t == 0 else TURN_DELTA_TOKENS
            s_front.total_cost_usd += token_cost(uncached, cached, OUTPUT_TOKENS, True)
            s_front.total_input_tokens += uncached + cached
            s_front.cached_input_tokens += cached
            s_front.total_turns += 1
            pass_prob = 0.92 if is_hard else 0.99
            if frontier_rolls[t] < pass_prob:
                s_front.turns_passed += 1
            prefix += TURN_DELTA_TOKENS + OUTPUT_TOKENS

        # 2. Naive per-turn router (switches root model on every hard/easy transition)
        prefix = INITIAL_PREFIX_TOKENS
        prev_model = None
        s_naive = stats["naive_per_turn_router"]
        for t in range(TURNS_PER_SESSION):
            is_hard = hard_flags[t]
            cur_model = "frontier" if is_hard else "fast"
            switched = prev_model is not None and cur_model != prev_model
            if switched:
                s_naive.model_switches += 1
            if t == 0 or switched:
                # Cache miss: new model must re-prefill the full conversation prefix
                cached = 0
                uncached = prefix + (0 if t == 0 else TURN_DELTA_TOKENS)
            else:
                cached = prefix
                uncached = TURN_DELTA_TOKENS
            s_naive.total_cost_usd += token_cost(
                uncached, cached, OUTPUT_TOKENS, cur_model == "frontier"
            )
            s_naive.total_input_tokens += uncached + cached
            s_naive.cached_input_tokens += cached
            s_naive.total_turns += 1
            pass_prob = 0.92 if is_hard else 0.95
            roll = frontier_rolls[t] if is_hard else fast_rolls[t]
            if roll < pass_prob:
                s_naive.turns_passed += 1
            prev_model = cur_model
            prefix += TURN_DELTA_TOKENS + OUTPUT_TOKENS

        # 3. Cache-aware Cascade (fast root model owns prefix; stateless frontier critic on hard turns)
        prefix = INITIAL_PREFIX_TOKENS
        s_fusion = stats["fusion_cache_aware_cascade"]
        for t in range(TURNS_PER_SESSION):
            is_hard = hard_flags[t]
            # Root fast model stays pinned -> high cache hit rate
            cached = 0 if t == 0 else prefix
            uncached = prefix if t == 0 else TURN_DELTA_TOKENS
            cost = token_cost(uncached, cached, OUTPUT_TOKENS, False)
            total_in = uncached + cached
            cached_in = cached

            if is_hard:
                # Stateless sidecar escalation on compact diff/context (no root switch)
                cost += token_cost(COMPACT_ESCALATION_TOKENS, 0, OUTPUT_TOKENS, True)
                total_in += COMPACT_ESCALATION_TOKENS

            s_fusion.total_cost_usd += cost
            s_fusion.total_input_tokens += total_in
            s_fusion.cached_input_tokens += cached_in
            s_fusion.total_turns += 1
            pass_prob = 0.91 if is_hard else 0.95
            roll = frontier_rolls[t] if is_hard else fast_rolls[t]
            if roll < pass_prob:
                s_fusion.turns_passed += 1
            prefix += TURN_DELTA_TOKENS + OUTPUT_TOKENS

    return {name: st.summary() for name, st in stats.items()}


def main() -> None:
    results = run_simulation()
    front_cost = results["frontier_only"]["avg_cost_per_session_usd"]
    naive_cost = results["naive_per_turn_router"]["avg_cost_per_session_usd"]
    fusion_cost = results["fusion_cache_aware_cascade"]["avg_cost_per_session_usd"]

    cost_saving_vs_frontier_pct = round(100.0 * (1.0 - fusion_cost / front_cost), 2)
    cost_saving_vs_naive_pct = round(100.0 * (1.0 - fusion_cost / naive_cost), 2)

    report = {
        "sessions": NUM_SESSIONS,
        "turns_per_session": TURNS_PER_SESSION,
        "hard_turn_prob": HARD_TURN_PROB,
        "strategies": results,
        "comparisons": {
            "fusion_cost_saving_vs_frontier_pct": cost_saving_vs_frontier_pct,
            "fusion_cost_saving_vs_naive_pct": cost_saving_vs_naive_pct,
        },
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))

    # Sanity assertions
    assert results["fusion_cache_aware_cascade"]["cache_hit_rate_pct"] > 90.0
    assert (
        results["fusion_cache_aware_cascade"]["cache_hit_rate_pct"]
        > results["naive_per_turn_router"]["cache_hit_rate_pct"] + 30.0
    )
    assert cost_saving_vs_frontier_pct > 60.0
    assert fusion_cost < naive_cost


if __name__ == "__main__":
    main()
