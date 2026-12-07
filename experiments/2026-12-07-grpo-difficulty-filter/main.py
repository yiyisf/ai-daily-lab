#!/usr/bin/env python3
"""Offline simulation of Hugging Face GRPO task difficulty filtering & gated tool-call reward."""

import math
import random
import statistics


def clip(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def gated_group_rewards(outcomes: list[bool], tool_calls: list[int]) -> list[float]:
    """HF Harness Adapters reward: 1 + 0.1*clip(1 - n_calls/30, 0, 1), gated flat 1.0 on all-pass."""
    if all(outcomes):
        return [1.0 for _ in outcomes]
    rewards = []
    for ok, n_calls in zip(outcomes, tool_calls):
        if not ok:
            rewards.append(0.0)
        else:
            bonus = 0.1 * clip(1.0 - n_calls / 30.0, 0.0, 1.0)
            rewards.append(1.0 + bonus)
    return rewards


def build_task_pool(rng: random.Random, n_tasks: int = 300) -> list[float]:
    """True pass probability per task matching ~1/3 easy, ~1/3 mixed, ~1/3 hard."""
    probs: list[float] = []
    for i in range(n_tasks):
        bucket = i % 3
        if bucket == 0:
            probs.append(rng.uniform(0.95, 1.0))   # mostly all-pass
        elif bucket == 1:
            probs.append(rng.uniform(0.25, 0.75))  # mixed learning signal
        else:
            probs.append(rng.uniform(0.0, 0.05))   # mostly all-fail
    return probs


def run_grpo_epoch(rng: random.Random, task_probs: list[float], n_groups: int = 240, k_rollouts: int = 8) -> dict[str, float]:
    zero_adv = 0
    all_pass = 0
    all_fail = 0
    for _ in range(n_groups):
        p = rng.choice(task_probs)
        outcomes = [rng.random() < p for _ in range(k_rollouts)]
        calls = [rng.randint(6, 28) for _ in range(k_rollouts)]
        rewards = gated_group_rewards(outcomes, calls)
        if all(outcomes):
            all_pass += 1
        elif not any(outcomes):
            all_fail += 1
        if statistics.pstdev(rewards) < 1e-12:
            zero_adv += 1
    useful = n_groups - zero_adv
    return {
        "zero_adv_pct": zero_adv / n_groups * 100.0,
        "useful_groups": float(useful),
        "all_pass_pct": all_pass / n_groups * 100.0,
        "all_fail_pct": all_fail / n_groups * 100.0,
    }


def qualify_tasks(rng: random.Random, task_probs: list[float], k_probe: int = 4) -> list[float]:
    kept = []
    for p in task_probs:
        probes = [rng.random() < p for _ in range(k_probe)]
        if any(probes) and not all(probes):
            kept.append(p)
    return kept


def main() -> None:
    rng = random.Random(20261207)
    pool = build_task_pool(rng, n_tasks=300)

    unfiltered = run_grpo_epoch(rng, pool, n_groups=240, k_rollouts=8)
    qualified = qualify_tasks(rng, pool, k_probe=4)
    filtered = run_grpo_epoch(rng, qualified, n_groups=240, k_rollouts=8)

    # Check gated reward shaping properties
    all_pass_rewards = gated_group_rewards([True] * 8, [5, 10, 15, 20, 25, 30, 8, 12])
    mixed_rewards = gated_group_rewards([True, True, False, False], [6, 24, 10, 15])

    assert statistics.pstdev(all_pass_rewards) == 0.0, "All-pass group must have zero std under gating"
    print("[PASS] Gated reward keeps 8/8 all-pass group std=0.0 to prevent premature stopping.")

    assert mixed_rewards[0] > mixed_rewards[1] > mixed_rewards[2] == 0.0
    print("[PASS] Mixed group rewards fewer tool calls higher (6 calls > 24 calls > failed).")

    speedup = filtered["useful_groups"] / max(unfiltered["useful_groups"], 1.0)
    assert filtered["zero_adv_pct"] < 25.0 and unfiltered["zero_adv_pct"] > 50.0
    print(
        f"[PASS] K=4 difficulty filtering cut zero-advantage groups from "
        f"{unfiltered['zero_adv_pct']:.1f}% to {filtered['zero_adv_pct']:.1f}% ({speedup:.2f}x useful groups)."
    )

    print(f"METRIC: qualified_pool_size = {len(qualified)} tasks")
    print(f"METRIC: unfiltered_zero_adv = {unfiltered['zero_adv_pct']:.1f} %")
    print(f"METRIC: filtered_zero_adv = {filtered['zero_adv_pct']:.1f} %")
    print(f"METRIC: effective_group_gain = {speedup:.2f} x")
    print(
        f"RESULT: 300 条任务经 K=4 预筛选保留 {len(qualified)} 条混合信号任务，"
        f"GRPO 零优势组占比由 {unfiltered['zero_adv_pct']:.1f}% 降至 {filtered['zero_adv_pct']:.1f}%，同等算力有效梯度组提升 {speedup:.2f} 倍。"
    )


if __name__ == "__main__":
    main()
